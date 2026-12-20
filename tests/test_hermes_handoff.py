"""Explicit Hermes-to-QA proof using a fixture transport and a real Git worktree."""
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path

import pytest

from backend.app.execution import ExecutionError
from backend.app.execution.executor import SourceBaseChanged
from backend.app.hermes_handoff import OfflineHermesHandoff, pin_handoff
from backend.app.localrun.workflow import TextEdit
from backend.app.storage import backup
from backend.app.storage.db import connect
from backend.app.taskflow.models import OwnerDecision
from backend.app.taskflow.service import Taskflow
from test_hermes_taskflow import declared_free_sdk_policy, fixture_director, FixtureRPC, prepare, step
from test_localrun import direct_python, git, manager, setup


@pytest.fixture
def planned(repository, declared_free_sdk_policy, setup):
    rpc = FixtureRPC()
    flow, run = prepare(repository, fixture_director(rpc))
    for _ in range(3):
        run = step(flow, run)
    base = git(setup[1], 'rev-parse', 'HEAD').strip()
    return flow, run, base, rpc


def approve(flow, run, pin):
    decision = OwnerDecision(idempotency_key='owner', expected_version=run.version,
                             decision='approve', reason=pin.approval_reason)
    return decision, flow.apply(run.run_id, decision)


def test_passing_qa_and_exact_diff_receipt_replay(planned, setup, tmp_path):
    flow, run, base, rpc = planned
    edits = (TextEdit('sample.py', 'VALUE = 2\n'),)
    pin = pin_handoff(run, base, edits)
    decision, approved = approve(flow, run, pin)
    assert flow.apply(run.run_id, decision) == approved
    assert approved.artifacts[-1].content.scope == 'planning_only'
    executor, session = manager(setup, django=True)
    handoff = OfflineHermesHandoff(flow, session, allowed_paths=frozenset({'sample.py'}))
    result = handoff.run(pin, decision, edits)
    assert result.qa.state == 'awaiting_review'
    assert result.qa.workspace.base_commit == base
    assert result.pin == pin
    report = json.loads((result.qa.bundle / 'qa-report.json').read_bytes())
    assert len(report['checks']) == 3
    assert [check['exit_code'] for check in report['checks']] == [0, 0, 0]
    diff = (result.qa.bundle / 'changes.diff').read_bytes()
    assert b'+VALUE = 2' in diff
    assert pin.approval_reason in (result.qa.bundle / 'requirements.md').read_text(encoding='utf-8')
    binding = handoff.review(result)
    assert binding['diff_sha256'] == sha256(diff).hexdigest()
    receipt = setup[2] / 'statement.json'
    statement = dict(schema_version=1, binding=binding, reviewer='synthetic reviewer',
                     verdict='approved', rationale='Fixture statement bound to the QA diff.')
    receipt.write_text(json.dumps(statement))
    review = handoff.review(result, receipt=receipt)
    assert review['integrity_valid'] and not review['reviewer_authenticated']
    assert not review['ready_for_pr'] and not review['ready_for_merge']
    statement['binding']['diff_sha256'] = '0' * 64
    receipt.write_text(json.dumps(statement))
    with pytest.raises(ExecutionError, match='different evidence'):
        handoff.review(result, receipt=receipt)
    assert handoff.run(pin, decision, edits) is result
    recorded = flow.conn.execute(
        'SELECT bundle_id, manifest_sha256 FROM taskflow_handoffs WHERE run_id=?',
        (pin.run_id,),
    ).fetchone()
    assert tuple(recorded) == (result.qa.run_id, result.qa.manifest_sha256)
    with closing(connect(tmp_path / 'repository.db')) as reopened:
        restarted = OfflineHermesHandoff(Taskflow(reopened, mode='hermes'), session,
                                          allowed_paths=frozenset({'sample.py'}))
        with pytest.raises(ExecutionError, match='already recorded'):
            restarted.run(pin, decision, edits)
    assert len(list(setup[2].glob('*/manifest.json'))) == 1
    assert flow.get(run.run_id) == approved
    assert not approved.code_executed and not approved.qa_verified
    assert len(rpc.calls) == 3

    (Path(result.qa.workspace.path) / 'sample.py').write_text('VALUE = 3\n')
    with pytest.raises(ExecutionError, match='current evidence'):
        handoff.run(pin, decision, edits)
    with pytest.raises(ExecutionError, match='current evidence'):
        handoff.review(result)
    executor.cleanup(result.qa.workspace.id, discard_changes=True)


def test_approval_and_pin_fail_closed(planned, setup):
    flow, run, base, _ = planned
    edits = (TextEdit('sample.py', 'VALUE = 2\n'),)
    pin = pin_handoff(run, base, edits)
    executor, session = manager(setup)
    handoff = OfflineHermesHandoff(flow, session, allowed_paths=frozenset({'sample.py'}))
    decision = OwnerDecision(idempotency_key='owner', expected_version=run.version,
                             decision='approve', reason=pin.approval_reason)
    with pytest.raises(ExecutionError, match='not recorded'):
        handoff.run(pin, decision, edits)
    assert flow.get(run.run_id) == run
    decision, _ = approve(flow, run, pin)
    with pytest.raises(ExecutionError, match='exact handoff'):
        handoff.run(replace(pin, plan_id=pin.plan_id + 1), decision, edits)
    with pytest.raises(ExecutionError, match='mismatched'):
        handoff.run(pin, decision, (TextEdit('sample.py', 'VALUE = 3\n'),))
    # A saved approval replay alone must not override a changed current snapshot.
    with flow.transaction(write=True):
        flow.conn.execute('UPDATE taskflow_runs SET version=version+1 WHERE id=?', (run.run_id,))
    with pytest.raises(ExecutionError, match='Stale'):
        handoff.run(pin, decision, edits)
    assert list(executor.pool.iterdir()) == []
    assert list(setup[2].iterdir()) == []


def test_approved_path_outside_allowlist(planned, setup):
    flow, run, base, _ = planned
    edits = (TextEdit('test_sample.py', 'def test_fake(): pass\n'),)
    pin = pin_handoff(run, base, edits)
    decision, _ = approve(flow, run, pin)
    executor, session = manager(setup)
    handoff = OfflineHermesHandoff(flow, session, allowed_paths=frozenset({'sample.py'}))
    with pytest.raises(ExecutionError, match='allowlist'):
        handoff.run(pin, decision, edits)
    with pytest.raises(ExecutionError, match='workspace-relative'):
        TextEdit('../sample.py', 'VALUE = 2\n')
    assert list(executor.pool.iterdir()) == []


def test_stale_source_sha_refuses_worktree_and_retry(planned, setup):
    flow, run, base, _ = planned
    edits = (TextEdit('sample.py', 'VALUE = 2\n'),)
    pin = pin_handoff(run, base, edits)
    decision, _ = approve(flow, run, pin)
    executor, session = manager(setup)
    handoff = OfflineHermesHandoff(flow, session, allowed_paths=frozenset({'sample.py'}))
    git(setup[1], 'commit', '--allow-empty', '-m', 'advanced synthetic source')
    with pytest.raises(SourceBaseChanged):
        handoff.run(pin, decision, edits)
    with pytest.raises(ExecutionError, match='Previous handoff attempt'):
        handoff.run(pin, decision, edits)
    assert list(executor.pool.iterdir()) == []
    assert list(setup[2].iterdir()) == []


def test_interrupted_claim_blocks_another_connection_and_survives_restore(
    planned, setup, tmp_path, monkeypatch,
):
    flow, run, base, _ = planned
    edits = (TextEdit('sample.py', 'VALUE = 2\n'),)
    pin = pin_handoff(run, base, edits)
    decision, _ = approve(flow, run, pin)
    executor, session = manager(setup)
    allowed = frozenset({'sample.py'})
    source = tmp_path / 'repository.db'
    handoff = OfflineHermesHandoff(flow, session, allowed_paths=allowed)

    def interrupt_after_claim(*args, **kwargs):
        with closing(connect(source)) as other:
            other_handoff = OfflineHermesHandoff(Taskflow(other, mode='hermes'), session,
                                                 allowed_paths=allowed)
            with pytest.raises(ExecutionError, match='already recorded'):
                other_handoff.run(pin, decision, edits)
        raise InterruptedError('fixture stopped after durable claim')

    monkeypatch.setattr(session, 'run', interrupt_after_claim)
    with pytest.raises(InterruptedError):
        handoff.run(pin, decision, edits)
    snapshot = backup.create_backup(source, 'handoff.zip', root=tmp_path)
    metadata = snapshot['manifest']['metadata']
    assert metadata['row_counts']['taskflow_handoffs'] == 1
    assert metadata['unresolved_counts']['taskflow_handoffs.unresolved'] == 1
    assert metadata['operator_recovery_required'] is True
    backup.restore_backup('handoff.zip', 'restored.db', root=tmp_path)
    with closing(connect(tmp_path / 'restored.db')) as restored:
        restored_handoff = OfflineHermesHandoff(Taskflow(restored, mode='hermes'), session,
                                                allowed_paths=allowed)
        with pytest.raises(ExecutionError, match='already recorded'):
            restored_handoff.run(pin, decision, edits)
    assert list(executor.pool.iterdir()) == []
    assert list(setup[2].iterdir()) == []
