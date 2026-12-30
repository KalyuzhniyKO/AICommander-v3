import json
import pytest
from test_hermes_taskflow import (
    FixtureRPC,
    fixture_director,
    declared_free_sdk_policy,
    prepare,
    step,
)
from backend.app.taskflow import revisions as rev
from backend.app.taskflow.models import Command
from backend.app.taskflow.hermes_api import _verify_step_cost
from pathlib import Path


@pytest.mark.parametrize(
    "case", ["ok", "changed", "no_usage", "nonzero", "old_version"]
)
def test_review_loop(repository, declared_free_sdk_policy, monkeypatch, case):
    from backend.app import main

    class RPC(FixtureRPC):
        def __call__(self, cfg, payload, cancel):
            r = super().__call__(cfg, payload, cancel)
            r["usage"] = dict(prompt_tokens=10, completion_tokens=5, cost=0)
            if len(self.calls) == 3:
                r["summary"] = json.dumps(
                    dict(verdict="revise", findings=["Correct calculation"])
                )
            return r

    p = Path(main.settings.spend_policy_file)
    data = json.loads(p.read_text())
    data["routes"][0]["reported_cost_unit"] = "usd"
    p.write_text(json.dumps(data))
    monkeypatch.setattr(rev.profile, "PUBLIC", "synthetic/model")
    monkeypatch.setattr(rev.RevisionDirector, "check_sdk_layout", lambda self: None)
    monkeypatch.setattr(rev.RevisionDirector, "available", True)
    rpc = RPC()
    agent = fixture_director(rpc)
    flow, s = prepare(repository, agent)
    for _ in range(3):
        s = step(flow, s)
    _verify_step_cost(repository, s)
    assert s.artifacts[-1].content.verdict == "revise"

    def create(parent):
        return rev.create_revision(
            repository.conn, agent, parent.run_id, parent.version
        )

    with pytest.raises(rev.FlowError):
        create(s)
    monkeypatch.setattr(rev, "quota", lambda *_: None)
    if case != "ok":
        if case == "changed":

            def during_metadata(*args):
                assert not repository.conn.in_transaction
                flow.apply(
                    s.run_id,
                    Command(
                        action="cancel",
                        expected_version=s.version,
                        idempotency_key="concurrent",
                    ),
                )

            monkeypatch.setattr(rev, "quota", during_metadata)
        if case in ("nonzero", "no_usage"):
            cost = 1 if case == "nonzero" else None
            repository.conn.execute(
                "UPDATE spend_permissions SET usage_evidence_json=json_set(usage_evidence_json,'$.usage.cost',?) WHERE id=?",
                (cost, s.artifacts[0].provenance.operation_id),
            )
            repository.conn.commit()
        with pytest.raises(rev.FlowError):
            create(
                s.model_copy(update={"version": s.version - 1})
                if case == "old_version"
                else s
            )
        assert len(rpc.calls) == 3 and rev.latest(flow, s.task_id) == s.run_id
        return
    child = create(s)
    with pytest.raises(rev.FlowError):
        create(s)
    assert len(rpc.calls) == 3
    flow = rev.Taskflow(
        repository.conn,
        rev.for_run(repository.conn, agent, child.run_id),
        mode="hermes",
    )
    run = flow.apply(
        child.run_id,
        Command(idempotency_key="begin", expected_version=1, action="start"),
    )
    for _ in range(3):
        run = step(flow, run)
        _verify_step_cost(repository, run)
    assert run.status == "awaiting_owner" and run.owner_decision == "pending"
    assert run.artifacts[-1].content.verdict == "approve"
    assert "Correct calculation" in rpc.calls[-2]["context"]
    assert "Correct calculation" not in rpc.calls[-1]["context"]
    assert flow.get(s.run_id) == s
    with pytest.raises(rev.FlowError):
        create(run)
    assert len(rpc.calls) == 6


@pytest.mark.parametrize(
    "block",
    [
        "unknown",
        "quota",
        "tokens",
        "cooldown",
        "minute",
        "day",
        "paid",
        "unresolved",
        "ok",
    ],
)
def test_revision_preflight(block, monkeypatch, tmp_path):
    from unittest.mock import Mock
    from types import SimpleNamespace

    account = dict(
        remaining_requests=3,
        remaining_tokens=3 * (65536 + 2048),
        limits=dict(allow_paid=False, max_micro_usd=0),
        states={},
    )
    if block == "unknown":
        account["states"]["unknown"] = 1
    if block == "quota":
        account["remaining_requests"] = 2
    if block == "tokens":
        account["remaining_tokens"] -= 1
    if block == "paid":
        account["limits"]["allow_paid"] = True
    if block == "unresolved":
        (tmp_path / "unresolved").touch()
    runtime = Mock()
    runtime.status.return_value = {"accounts": [account] * 3}
    agent = SimpleNamespace(
        available=True,
        config=SimpleNamespace(model=rev.profile.PUBLIC),
        omni=SimpleNamespace(base_url=rev.profile.BASE),
        spending=runtime,
    )
    monkeypatch.setattr(rev.guard, "D", tmp_path)
    monkeypatch.setattr(rev.profile, "policy_gate", lambda: None)
    monkeypatch.setattr(
        rev, "time", SimpleNamespace(time=lambda: 90000, monotonic=lambda: 100)
    )
    verify = Mock()
    monkeypatch.setattr(rev.guard, "verify", verify)
    events = [dict(event="dispatch", time=89999)] * 18 if block == "minute" else []
    if block == "day":
        events = [dict(event="dispatch", time=89000)] * 48
    if block == "cooldown":
        events = [dict(event="rate_limited", time=89999, retry_until=90001)]
    (tmp_path / "events.jsonl").write_text("\n".join(map(json.dumps, events)))
    if block == "ok":
        rev.quota(agent, 1)
        verify.assert_called_once_with(145, minimum_requests=3)
    else:
        with pytest.raises(rev.FlowError):
            rev.quota(agent, 1)
        verify.assert_not_called()


def test_owner_refusal_preserves_reason_and_creates_fresh_cycle(repository, declared_free_sdk_policy, monkeypatch):
    from backend.app import main
    from backend.app.taskflow.models import OwnerDecision

    class RPC(FixtureRPC):
        def __call__(self, cfg, payload, cancel):
            result = super().__call__(cfg, payload, cancel)
            result['usage'] = dict(prompt_tokens=10, completion_tokens=5, cost=0)
            return result

    policy = Path(main.settings.spend_policy_file)
    data = json.loads(policy.read_text())
    data['routes'][0]['reported_cost_unit'] = 'usd'
    policy.write_text(json.dumps(data))
    monkeypatch.setattr(rev.profile, 'PUBLIC', 'synthetic/model')
    monkeypatch.setattr(rev.RevisionDirector, 'check_sdk_layout', lambda self: None)
    monkeypatch.setattr(rev.RevisionDirector, 'available', True)
    monkeypatch.setattr(rev, 'quota', lambda *_: None)
    rpc = RPC()
    agent = fixture_director(rpc)
    flow, parent = prepare(repository, agent)
    for _ in range(3):
        parent = step(flow, parent)
    assert parent.artifacts[-1].content.verdict == 'approve'
    def refusal(reason):
        return OwnerDecision(idempotency_key='owner-reject', expected_version=parent.version, decision='reject', reason=reason)
    with pytest.raises(rev.FlowError, match='причину'):
        flow.apply(parent.run_id, refusal('   '))
    assert flow.get(parent.run_id) == parent
    reason = 'Не подходит расчёт: учесть второй склад'
    rejected = flow.apply(parent.run_id, refusal(reason))
    assert rejected.status == 'blocked' and rejected.owner_decision == 'rejected'
    assert rejected.reason == reason and rejected.artifacts == parent.artifacts
    assert rejected.timeline[-1].reason == reason
    assert flow.apply(parent.run_id, refusal(reason)) == rejected
    with pytest.raises(rev.FlowError, match='доработки'):
        flow.apply(parent.run_id, Command(action='resume', expected_version=rejected.version, idempotency_key='resume-old'))
    child = rev.create_revision(repository.conn, agent, rejected.run_id, rejected.version)
    assert child.run_id != rejected.run_id and child.status == 'planned' and not child.artifacts
    assert reason in child.timeline[0].reason
    with pytest.raises(rev.FlowError):
        rev.create_revision(repository.conn, agent, rejected.run_id, rejected.version)
    flow = rev.Taskflow(repository.conn, rev.for_run(repository.conn, agent, child.run_id), mode='hermes')
    child = flow.apply(child.run_id, Command(idempotency_key='begin', expected_version=1, action='start'))
    for _ in range(3):
        child = step(flow, child)
        _verify_step_cost(repository, child)
        assert json.loads(rpc.calls[-1]['context'])['owner_feedback'] == reason
    assert child.status == 'awaiting_owner' and child.owner_decision == 'pending'
    assert child.artifacts[-1].content.verdict == 'approve'
    assert len(rpc.calls) == 6 and flow.get(rejected.run_id) == rejected
