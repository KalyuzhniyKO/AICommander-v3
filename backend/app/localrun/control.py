"""Owner-triggered inventory pilot. Files are private, exclusive and never retried."""

import json
import os
from pathlib import Path
import subprocess

from ..execution import OfflineExecutor
from ..execution.executor import _no_links
from ..hermes_handoff import OfflineHermesHandoff, pin_handoff
from ..qa import python_commands
from ..taskflow.models import OwnerDecision
from ..taskflow.service import digest
from .codex_pilot import (
    CodexProposal,
    CodexSubscriptionChild,
    FIXTURE_REQUIREMENT,
    inventory_proposal,
)
from .demo import synthetic_session
from .draft import Draft, require
from .review import review_context
from .workflow import LocalQaSession, _read, _write, read_bundle


def child():
    return CodexSubscriptionChild(
        *(Path(os.environ["PILOT_" + key]) for key in ("CODEX", "LOGIN", "SCRATCH"))
    )


def signed(root, statement):
    signature = root / "approval.sig"
    _read(signature, 16384)
    subprocess.run(
        [
            "/usr/bin/ssh-keygen",
            "-Y",
            "verify",
            "-f",
            str(root.parent / "allowed_signers"),
            "-I",
            "inventory-reviewer",
            "-n",
            "aicommander-review",
            "-s",
            str(signature),
        ],
        input=statement,
        check=True,
        timeout=5,
        capture_output=True,
        env={"PATH": "/usr/bin:/bin"},
    )


def control(flow, rid, action, expected):
    run = flow.get(rid)
    state = dict(run_id=rid, stage="disabled", ready_for_merge=False)
    configured = os.getenv("PILOT_ROOT")
    if not configured:
        require(action == "status")
        return state
    parent = Path(configured)
    _no_links(parent)
    require(
        parent.is_absolute()
        and parent.is_dir()
        and os.name == "posix"
        and parent.stat().st_uid == os.getuid()
        and not parent.stat().st_mode & 0o077
    )
    root = parent / str(rid)
    _no_links(root)
    fixture = root / "fixture"
    python = os.environ["PILOT_PYTHON"]
    require(
        any(
            a.type == "requirements"
            and a.content.acceptance_criteria == [FIXTURE_REQUIREMENT]
            for a in run.artifacts
        )
        and run.artifacts[-1].type == "review"
        and run.artifacts[-1].content.verdict == "approve"
    )
    if action == "propose":
        require(run.status == "awaiting_owner" and expected == str(run.version))
        root.mkdir(mode=0o700)
        session = synthetic_session(fixture, python)
        base = session.executor._git(
            session.executor.repository, "rev-parse", "HEAD"
        ).strip()
        proposal = inventory_proposal(child())
        pin = pin_handoff(run, base, (proposal.edit(),))
        _write(
            root / "proposal",
            json.dumps(
                dict(
                    base=base,
                    version=run.version,
                    reason=pin.approval_reason,
                    edit=dict(schema_version=1, **vars(proposal)),
                )
            ).encode(),
        )
    if not (root / "proposal").exists():
        require(action == "status")
        return dict(
            state, stage="interrupted" if root.exists() else "plan", version=run.version
        )
    item = json.loads(_read(root / "proposal", 4096))
    edit = CodexProposal.parse(item["edit"]).edit()
    pin = pin_handoff(run, item["base"], (edit,))
    require(pin.approval_reason == item["reason"])
    state.update(
        stage="proposal",
        approval=item["reason"],
        base=item["base"],
        proposal=item["edit"],
    )
    if action == "qa":
        require(expected == item["reason"])
        executor = OfflineExecutor(
            allowed_root=fixture,
            repository=fixture / "source",
            pool=fixture / "worktrees",
            commands=python_commands(python, django_settings="qa_settings"),
        )
        require(
            executor._git(executor.repository, "rev-parse", "HEAD").strip()
            == item["base"]
        )
        session = LocalQaSession(
            executor, django=True, evidence_directory=fixture / "evidence"
        )
        # Lifecycle commands share this key space. Bind new QA decisions to
        # the exact proposal and retain replay of already recorded approvals.
        key = "inventory-qa-" + pin.approval_reason.split()[-1][:48]
        if run.owner_decision == "approved" and run.reason == pin.approval_reason:
            if not flow.conn.execute(
                "SELECT 1 FROM taskflow_commands WHERE run_id=? AND key_hash=?",
                (rid, digest(key)),
            ).fetchone():
                key = f"inventory-{rid}"
        decision = OwnerDecision(
            idempotency_key=key,
            expected_version=item["version"],
            decision="approve",
            reason=pin.approval_reason,
        )
        flow.apply(rid, decision)
        OfflineHermesHandoff(
            flow, session, allowed_paths=frozenset({"inventory.py"})
        ).run(pin, decision, (edit,))
    row = flow.conn.execute(
        "SELECT * FROM taskflow_handoffs WHERE run_id=?", (rid,)
    ).fetchone()
    if not row or not row["bundle_id"]:
        require(action in ("status", "propose"))
        return dict(state, stage="interrupted" if row else "proposal")
    current = flow.get(rid)
    require(current.reason == item["reason"] and current.owner_decision == "approved")
    evidence = fixture / "evidence"
    directory = evidence / row["bundle_id"]
    bundle = read_bundle(directory, allowed_root=evidence)
    sha = row["manifest_sha256"]
    require(
        bundle["manifest_sha256"] == sha
        and bundle["manifest"]["base_commit"] == item["base"]
    )
    state.update(
        stage="qa_failed",
        manifest=sha,
        diff=bundle["artifacts"]["changes.diff"],
        checks=[
            dict(command=c["command_id"], exit_code=c["exit_code"])
            for c in bundle["qa_report"]["checks"]
        ],
    )
    if bundle["manifest"]["state"] != "awaiting_review":
        require(action in ("status", "qa"))
        return state
    binding = review_context(
        directory, allowed_root=evidence, expected_manifest_sha256=sha
    )
    state.update(stage="review")
    if not os.getenv("PILOT_REPOSITORY"):
        require(action in ("status", "qa"))
        return state
    draft = Draft()
    statement = json.dumps(
        dict(approve=binding, repository=draft.repo, base=draft.base, run=rid),
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    state.update(destination=draft.repo, remote_base=draft.base)
    if action == "qa":
        _write(root / "approval", statement)
    require(_read(root / "approval", 16384) == statement)
    if action == "draft":
        require(expected == sha)
        signed(root, statement)
        _write(root / "publishing", statement)
        record = draft.publish(sha, edit.content)
        _write(root / "draft", json.dumps(record).encode())
    if (root / "draft").exists():
        record = json.loads(_read(root / "draft", 4096))
        require(record["manifest"] == sha)
        state.update(stage="draft", pr=record)
        if action in ("draft", "ci"):
            state.update(ci=draft.check(record))
    elif (root / "publishing").exists():
        state.update(stage="interrupted")
    elif (root / "approval.sig").exists():
        signed(root, statement)
        state.update(stage="reviewed")
    require(action != "ci" or "ci" in state)
    return state
