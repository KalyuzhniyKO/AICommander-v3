"""Two physical connections, real transitions and a deterministic SQLite write barrier."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Event
import json
from pathlib import Path

import pytest

from backend.app.storage.db import connect
from backend.app.taskflow import revisions
from backend.app.taskflow.models import OwnerDecision
from backend.app.taskflow.service import FlowError
from test_hermes_taskflow import (
    FixtureRPC,
    fixture_director,
    prepare,
    step,
    declared_free_sdk_policy,
)


@pytest.mark.parametrize("child_first", [True, False])
@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_serialized_owner_and_revision(
    repository, tmp_path, monkeypatch, child_first, decision
):
    from backend.app import main

    class RPC(FixtureRPC):
        def __call__(self, cfg, payload, cancel):
            reply = super().__call__(cfg, payload, cancel)
            reply["usage"] = dict(prompt_tokens=10, completion_tokens=5, cost=0)
            if len(self.calls) == 3:
                reply["summary"] = json.dumps(
                    dict(verdict="revise", findings=["Check units"])
                )
            return reply

    path = Path(main.settings.spend_policy_file)
    policy = json.loads(path.read_text())
    policy["routes"][0]["reported_cost_unit"] = "usd"
    path.write_text(json.dumps(policy))
    monkeypatch.setattr(revisions.profile, "PUBLIC", "synthetic/model")
    monkeypatch.setattr(revisions, "quota", lambda *_: None)
    rpc = RPC()
    director = fixture_director(rpc)
    flow, parent = prepare(repository, director)
    for _ in range(3):
        parent = step(flow, parent)
    rid = parent.run_id
    owner = OwnerDecision(
        idempotency_key="owner-race",
        decision=decision,
        expected_version=parent.version,
        reason="Please check quantities",
    )
    with closing(connect(tmp_path / "repository.db")) as other:
        assert other is not repository.conn
        writer = other if child_first else repository.conn
        waiter = repository.conn if child_first else other
        reached, release, contending = Event(), Event(), Event()

        def pause(sql):
            if sql.startswith(
                "INSERT INTO taskflow_runs" if child_first else "UPDATE taskflow_runs"
            ):
                if writer.in_transaction:
                    reached.set()
                release.wait(8)

        writer.set_trace_callback(pause)
        waiter.set_trace_callback(
            lambda sql: contending.set() if sql == "BEGIN IMMEDIATE" else None
        )

        def create():
            return revisions.create_revision(other, director, rid, parent.version)

        def decide():
            return flow.apply(rid, owner)

        first, second = (create, decide) if child_first else (decide, create)
        with ThreadPoolExecutor(max_workers=2) as pool:
            winner = pool.submit(first)
            try:
                assert reached.wait(5)
                loser = pool.submit(second)
                assert contending.wait(4) and not loser.done()
            finally:
                release.set()
            result = winner.result(timeout=8)
            with pytest.raises(FlowError) as exc:
                loser.result(timeout=8)
        if child_first:
            assert exc.value.code == "superseded_plan"
            assert flow.get(rid) == parent and result.status == "planned"
            assert flow.get(result.run_id) == result
        else:
            assert exc.value.code == "revision_blocked"
            assert flow.apply(rid, owner) == result and flow.get(rid) == result
            assert result.version == parent.version + 1
        assert len(flow.list_for_task(parent.task_id)) == 1 + int(child_first)
        assert not other.in_transaction and not repository.conn.in_transaction
        assert len(rpc.calls) == 3
