"""Deterministic Codex-subscription pilot tests; no live model or network call."""
import json

import pytest

from test_localrun import direct_python

from backend.app.execution import ExecutionError
from backend.app.localrun.codex_pilot import (
    CodexProposal, CodexSubscriptionChild, run_codex_pilot,
)


class StubChild:
    def __init__(self, value):
        self.value = value
        self.prompt = None

    def propose(self, prompt):
        self.prompt = prompt
        return self.value


@pytest.mark.parametrize('value', [
    'not json',
    {'schema_version': 1, 'path': 'other.py', 'function': 'receive', 'body': 'return stock + quantity'},
    {'schema_version': 1, 'path': 'inventory.py', 'function': 'receive', 'body': 'return stock - quantity'},
    {'schema_version': 1, 'path': 'inventory.py', 'function': 'receive', 'body': '```python\nreturn stock + quantity\n```'},
    {'schema_version': 1, 'path': 'inventory.py', 'function': 'receive', 'body': 'return stock + quantity', 'extra': True},
])
def test_wrong_child_outputs_are_rejected(value):
    with pytest.raises(ExecutionError):
        CodexProposal.parse(value)


def test_pilot_requires_opt_in_and_rejects_api_keys(tmp_path, direct_python):
    child = StubChild({'schema_version': 1, 'path': 'inventory.py', 'function': 'receive',
                       'body': 'return stock + quantity'})
    with pytest.raises(ExecutionError, match='explicit opt-in'):
        run_codex_pilot(tmp_path / 'not-opted-in', direct_python, child)
    with pytest.raises(ExecutionError, match='no API key'):
        run_codex_pilot(tmp_path / 'api-key', direct_python, child, opt_in=True, api_key='secret')


def test_pilot_uses_real_localrun_qa_and_binds_owner_review(tmp_path, direct_python):
    child = StubChild(json.dumps({'schema_version': 1, 'path': 'inventory.py',
                                  'function': 'receive', 'body': 'return stock + quantity'}))
    result = run_codex_pilot(tmp_path / 'pilot', direct_python, child, opt_in=True)
    assert result.qa.state == 'awaiting_review'
    assert result.qa.qa_passed and result.owner_decision == 'required'
    assert not result.ready_for_pr and not result.ready_for_merge
    assert result.review_binding['diff_sha256']
    diff = (result.qa.bundle / 'changes.diff').read_text(encoding='utf-8')
    assert [line for line in diff.splitlines() if line.startswith(('+++', '---'))] == [
        '--- a/inventory.py', '+++ b/inventory.py',
    ]
    assert '+    return stock + quantity' in diff
    assert set(path.name for path in (tmp_path / 'pilot' / 'source').iterdir()) >= {
        'inventory.py', 'test_inventory.py', 'qa_settings.py', '.gitignore',
    }


def test_cli_wrapper_rejects_api_key_configuration(monkeypatch, tmp_path):
    monkeypatch.setenv('OPENAI_API_KEY', 'fixture-secret')
    with pytest.raises(ExecutionError, match='API keys'):
        CodexSubscriptionChild(tmp_path / 'codex', tmp_path, tmp_path).propose('fixed prompt')
