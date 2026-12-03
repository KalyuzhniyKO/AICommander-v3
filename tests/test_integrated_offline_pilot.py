"""Synthetic pilot across the HTTP API, budget preflight and offline handoff."""
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path

import pytest

from backend.app import main
from backend.app.budgets.runtime import SpendDenied
from backend.app.hermes_handoff import OfflineHermesHandoff, pin_handoff
from backend.app.localrun import TextEdit
from backend.app.localrun.demo import synthetic_session
from backend.app.localrun.turnkey import CRITERION
from backend.app.storage.db import connect
from backend.app.taskflow import hermes_api
from backend.app.taskflow.live_acceptance import check_configuration, run_acceptance
from backend.app.taskflow.models import HermesRunSnapshot, OwnerDecision
from backend.app.taskflow.service import Taskflow
from test_hermes_taskflow import FixtureRPC, declared_free_sdk_policy, fixture_director
from test_localrun import direct_python, git


class InventoryRPC(FixtureRPC):
    """Deterministic replies at the transport boundary, with real v2 validation."""

    def __call__(self, config, payload, cancelled):
        reply = super().__call__(config, payload, cancelled)
        if payload['role'] == 'analyst':
            reply['summary'] = json.dumps({
                'objective': 'Fix stock receipt in the synthetic inventory module.',
                'acceptance_criteria': [CRITERION],
            })
        elif payload['role'] == 'developer':
            reply['summary'] = json.dumps({
                'steps': ['Add received quantity to stock in inventory.py.', 'Run the existing test.'],
            })
        return reply


def test_offline_pilot_http_plan_to_review(client, tmp_path, monkeypatch, direct_python,
                                           declared_free_sdk_policy):
    rpc = InventoryRPC()
    check_configuration(fixture_director(rpc), main.settings)
    assert rpc.calls == []
    monkeypatch.setattr(hermes_api, 'HermesDirector', lambda *_: fixture_director(rpc))

    response = client.post('/tasks', json={'description': CRITERION})
    assert response.status_code == 200
    task_id = response.json()['id']
    response = client.post(f'/taskflow/v2/tasks/{task_id}/runs',
                           json={'idempotency_key': 'pilot', 'max_steps': 3})
    assert response.status_code == 200
    run = HermesRunSnapshot.model_validate(response.json())
    path = f'/taskflow/v2/runs/{run.run_id}'
    for index, action in enumerate(('start', 'step', 'step', 'step')):
        response = client.post(path + '/commands', json={
            'idempotency_key': f'{action}-{index}', 'expected_version': run.version,
            'action': action,
        })
        assert response.status_code == 200
        run = HermesRunSnapshot.model_validate(response.json())
    assert run.status == 'awaiting_owner'
    assert [call['role'] for call in rpc.calls] == ['analyst', 'developer', 'reviewer']
    assert run.artifacts[-1].content.scope == 'planning_only'

    session = synthetic_session(tmp_path / 'inventory', direct_python)
    source = session.executor.repository
    base = git(source, 'rev-parse', 'HEAD').strip()
    edits = (TextEdit('inventory.py', 'def receive(stock, quantity):\n    return stock + quantity\n'),)
    pin = pin_handoff(run, base, edits)
    decision = OwnerDecision(idempotency_key='pilot-owner', expected_version=run.version,
                             decision='approve', reason=pin.approval_reason)
    response = client.post(path + '/owner-decision', json=decision.model_dump(mode='json'))
    assert response.status_code == 200
    approval = HermesRunSnapshot.model_validate(response.json())
    assert approval.status == 'done' and approval.owner_decision == 'approved'
    assert not approval.code_executed and not approval.qa_verified

    with closing(connect(tmp_path / 'test.db')) as conn:
        handoff = OfflineHermesHandoff(Taskflow(conn, mode='hermes'), session,
                                        allowed_paths=frozenset({'inventory.py'}))
        result = handoff.run(pin, decision, edits)
        assert result.qa.state == 'awaiting_review'
        assert result.qa.workspace.base_commit == base
        assert handoff.run(pin, decision, edits) is result

        # Read QA evidence via the application. The fixture reviewer reads the
        # executed diff and report independently of the planning reviewer.
        monkeypatch.setattr(main, 'settings', replace(main.settings, local_review_root=str(session.evidence)))
        response = client.get('/local-reviews/' + result.qa.run_id)
        assert response.status_code == 200
        qa = response.json()
        assert qa['integrity_valid']
        assert [check['exit_code'] for check in qa['qa_report']['checks']] == [0, 0, 0]
        assert CRITERION in qa['artifacts']['requirements.md']
        diff = qa['artifacts']['changes.diff']
        assert [line for line in diff.splitlines() if line.startswith('diff --git ')] == [
            'diff --git a/inventory.py b/inventory.py',
        ]
        changes = [line for line in diff.splitlines()
                   if line.startswith(('+', '-')) and not line.startswith(('+++', '---'))]
        assert changes == ['-    return stock - quantity', '+    return stock + quantity']
        binding = handoff.review(result)
        assert binding['diff_sha256'] == sha256(diff.encode('utf-8')).hexdigest()
        receipt = session.evidence / 'inventory-review.json'
        receipt.write_text(json.dumps({
            'schema_version': 1, 'binding': binding, 'reviewer': 'synthetic diff reviewer',
            'verdict': 'approved', 'rationale': 'Inventory-only addition implements the criterion and QA passed.',
        }), encoding='utf-8')
        review = handoff.review(result, receipt=receipt)
        assert review['integrity_valid'] and review['verdict'] == 'approved'
        assert not review['reviewer_authenticated'] and not review['reviewer_independence_verified']
        assert not review['ready_for_pr'] and not review['ready_for_merge']

    assert len(rpc.calls) == 3
    assert git(source, 'rev-parse', 'HEAD').strip() == base
    assert git(source, 'status', '--porcelain') == ''
    session.executor.cleanup(result.qa.workspace.id, discard_changes=True)


def test_unverified_route_blocks_acceptance_without_dispatch_or_spend(tmp_path,
                                                                    declared_free_sdk_policy):
    policy = Path(main.settings.spend_policy_file)
    document = json.loads(policy.read_text(encoding='utf-8'))
    document['routes'][0]['fixed_route_verified'] = False
    policy.write_text(json.dumps(document), encoding='utf-8')
    rpc = InventoryRPC()
    director = fixture_director(rpc)

    with pytest.raises(SpendDenied, match='provider_caps_unknown'):
        check_configuration(director, main.settings)
    database = tmp_path / 'acceptance.sqlite3'
    assert not database.exists()
    with pytest.raises(SpendDenied, match='provider_caps_unknown'):
        run_acceptance(director, tmp_path, main.settings)
    assert rpc.calls == []
    with closing(connect(database)) as conn:
        counts = conn.execute("""
            SELECT
                (SELECT count(*) FROM tasks),
                (SELECT count(*) FROM spend_permissions),
                (SELECT count(*) FROM spend_approvals),
                (SELECT count(*) FROM budget_requests)
        """).fetchone()
    assert tuple(counts) == (0, 0, 0, 0)
