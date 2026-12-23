"""Fresh immutable Hermes revisions for a reviewed free-only plan."""

import json
import time
from .hermes import HermesDirector
from ..budgets.runtime import usage_from_response
from .service import Taskflow, FlowError, digest
from .models import HermesCreateRun
from ..nemotron import guard, profile


def require(ok):
    if not ok:
        raise FlowError(
            "revision_blocked",
            "Исправление остановлено. Проверьте версию, ревью, бесплатный маршрут и квоту.",
        )


def quota(agent, task):
    require(
        agent.available
        and agent.config.model == profile.PUBLIC
        and agent.omni.base_url == profile.BASE
    )
    for role in ("analyst", "developer", "reviewer"):
        agent.spending.route("omniroute", profile.PUBLIC, role, profile.BASE)
    report = agent.spending.status(task)
    require(
        len(report["accounts"]) == 3
        and all(
            x["remaining_requests"] >= 3
            and x["remaining_tokens"] >= 3 * (65536 + 2048)
            and not x["limits"]["allow_paid"]
            and not x["limits"]["max_micro_usd"]
            and not x.get("overrun")
            and not any(
                x["states"].get(s) for s in ("unknown", "reserved", "dispatched")
            )
            for x in report["accounts"]
        )
    )
    profile.policy_gate()
    require(not (guard.D / "unresolved").exists())
    now = int(time.time())
    events = list(guard.history())
    require(
        sum(e["event"] == "dispatch" and e["time"] >= now - now % 86400 for e in events)
        <= 47
    )
    require(
        sum(e["event"] == "dispatch" and e["time"] >= now - 60 for e in events) <= 17
    )
    require(all(e.get("retry_until", 0) <= now for e in events))
    deadline = time.monotonic() + 45
    guard.verify(deadline, minimum_requests=3)


def verify_cost(conn, item, run):
    row = conn.execute(
        """SELECT p.usage_evidence_json FROM spend_permissions p
        JOIN taskflow_operations o ON o.id=p.id AND o.run_id=p.run_id
        WHERE p.id=? AND p.run_id=? AND p.task_id=? AND p.provider='omniroute'
        AND p.origin='hermes' AND p.role=? AND p.model_id=? AND p.state='completed'
        AND o.state='succeeded' AND o.role=p.role""",
        (
            item.provenance.operation_id,
            run.run_id,
            run.task_id,
            item.role,
            item.provenance.model_id,
        ),
    ).fetchone()
    require(row is not None)
    try:
        proof = json.loads(row["usage_evidence_json"] or "{}")
        require(isinstance(proof, dict) and proof.get("reported_cost_unit") == "usd")
        usage = usage_from_response({"usage": proof.get("usage")}, cost_unit="usd")
        require(usage is not None and usage.cost_micro_usd == 0)
    except (TypeError, ValueError):
        raise FlowError(
            "auto_cost_unconfirmed", "Стоимость шага не подтверждена"
        ) from None


def source(flow, rid, version):
    run = flow.get(rid)
    require(
        run.status == "awaiting_owner"
        and run.owner_decision == "pending"
        and run.version == version
    )
    require(len(run.artifacts) >= 3 and run.artifacts[-1].role == "reviewer")
    review = run.artifacts[-1].content
    require(
        review.verdict == "revise"
        and review.findings
        and review.plan == run.artifacts[-2].content
    )
    for item in run.artifacts:
        require(item.provenance.model_id == profile.PUBLIC)
        verify_cost(flow.conn, item, run)
        row = flow.conn.execute(
            "SELECT goal FROM taskflow_operations WHERE id=?",
            (item.provenance.operation_id,),
        ).fetchone()
        require(row["goal"] == flow._task(run.task_id))
    return run


class RevisionDirector(HermesDirector):
    def __init__(self, agent, prior):
        super().__init__(agent.config, agent.omni, runner=agent.runner)
        self.spending = agent.spending
        self.prior = prior

    @property
    def binding(self):
        r = self.prior
        return f"revision1:{r.run_id}:{r.version}:" + digest(
            [super().binding, r.artifacts[-1].model_dump(mode="json")]
        )

    def check_parent(self, conn, latest_id):
        flow = Taskflow(conn, mode="hermes")
        require(latest(flow, self.prior.task_id) == latest_id)
        require(flow._snapshot(self.prior.run_id) == self.prior)

    def reserve_budget(self, conn, **kwargs):
        self.check_parent(conn, kwargs["run_id"])
        return super().reserve_budget(conn, **kwargs)

    def _payload(self, role, goal, inputs, operation_id):
        p = super()._payload(role, goal, inputs, operation_id)
        review = self.prior.artifacts[-1].content
        evidence = json.loads(p["context"])
        props = p["output_schema"]["properties"]
        if role != "reviewer":
            evidence["revision"] = {
                "previous_run": self.prior.run_id,
                "previous_document": review.plan.steps,
                "findings": review.findings,
                "previous_criteria": review.plan.requirements.acceptance_criteria,
            }
            if role == "analyst":
                props["acceptance_criteria"].update(minItems=3, maxItems=3)
                instruction = (
                    "Сохрани цель, ограничения и смысл исходных критериев. Сформулируй три коротких проверяемых критерия "
                    "с учётом замечаний. Не выдумывай дополнительных требований и не ссылайся на номера разделов. "
                    "Исправленная версия заменяет предыдущую полностью, включая ошибочные промежуточные расчёты."
                )
            else:
                count = len(review.plan.steps)
                require(1 <= count <= 24)
                props["steps"].update(minItems=count, maxItems=count)
                instruction = (
                    "Переработай previous_document по каждому замечанию findings. Сохрани полезное содержание, "
                    "согласуй цифры и сроки, устрани противоречия и языковые ошибки. Новый текст полностью заменяет старую версию "
                    "и её промежуточный проект. В steps дай готовый самостоятельный документ, каждый раздел отдельной строкой, "
                    "а не инструкции по его подготовке. Не добавляй самооценок, чужих слов и комментариев о процессе. "
                    "Только условные данные. До 45 слов на раздел."
                )
        else:
            # Do not leak the preceding verdict into a fresh review.
            schema = p["output_schema"]
            schema["properties"] = {k: props[k] for k in ("findings", "verdict")}
            schema["required"] = ["findings", "verdict"]
            props["findings"].update(minItems=1, maxItems=4)
            instruction = (
                "Ты независимый проверяющий. Проверь по содержанию все абзацы steps в артефакте plan "
                "относительно acceptance_criteria и исходной цели. Сначала в findings дай конкретные результаты проверки "
                "с опорой на текст, перепроверь арифметику. Не вводи новые критерии. При существенной ошибке или пропуске "
                "укажи точную правку и verdict revise. Если критерии выполнены, verdict approve. Это проверка плана, не исполнения."
            )
        p["context"] = json.dumps(evidence, ensure_ascii=False).replace(
            self.omni.api_key, "[REDACTED]"
        )
        p["instruction"] += " " + instruction
        return p


def latest(flow, task):
    return flow.conn.execute(
        "SELECT max(id) FROM taskflow_runs WHERE task_id=? AND director_mode='hermes'",
        (task,),
    ).fetchone()[0]


def create_revision(conn, agent, rid, version):
    flow = Taskflow(conn, agent, mode="hermes")
    parent = source(flow, rid, version)
    require(latest(flow, parent.task_id) == rid)
    quota(agent, parent.task_id)
    director = RevisionDirector(agent, parent)
    child = Taskflow(conn, director, mode="hermes")
    # No metadata I/O inside the write transaction. Recheck after the network calls.
    result = child.create(
        parent.task_id,
        HermesCreateRun(idempotency_key=f"revision-{rid}-{version}", max_steps=3),
        before_insert=lambda: director.check_parent(conn, rid),
    )
    require(
        result.status == "planned"
        and child._run(result.run_id)["director_binding"] == director.binding
    )
    return result


def is_revision(conn, rid):
    row = conn.execute(
        "SELECT director_binding FROM taskflow_runs WHERE id=? AND director_mode='hermes'",
        (rid,),
    ).fetchone()
    return bool(row and row["director_binding"].startswith("revision1:"))


def for_run(conn, agent, rid):
    flow = Taskflow(conn, agent, mode="hermes")
    row = flow._run(rid)
    binding = row["director_binding"]
    snapshot = flow.get(rid)
    for item in snapshot.artifacts:
        verify_cost(conn, item, snapshot)
    if not binding.startswith("revision1:"):
        return agent
    _, parent_id, version, _ = binding.split(":")
    parent = source(flow, int(parent_id), int(version))
    require(row["task_id"] == parent.task_id and latest(flow, parent.task_id) == rid)
    result = RevisionDirector(agent, parent)
    require(result.binding == binding)
    return result
