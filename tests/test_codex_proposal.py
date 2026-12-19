"""Review-only proposals; real Git fixture, stub model, no executable edit."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from backend.app.execution import ExecutionError
from backend.app.localrun import codex_proposal as proposal

pytestmark = [
    pytest.mark.skipif(not shutil.which('git'), reason='Git required'),
    pytest.mark.skipif(os.name != 'posix', reason='Codex pilot requires POSIX directory validation'),
]


@pytest.fixture
def plan(tmp_path, monkeypatch):
    repo = tmp_path / 'repo'
    repo.mkdir()
    source = 'def meaning():\n    return 41\n'
    (repo / 'feature.py').write_text(source, encoding='utf-8')
    (repo / 'other.py').write_text('OUT_OF_SCOPE_DATA = 559231\n')
    def git(*args):
        return subprocess.check_output(['git', '-C', str(repo), '-c', 'core.hooksPath=/dev/null', *args],
                                       text=True, stderr=subprocess.DEVNULL).strip()
    git('init')
    git('add', '.')
    git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
        'commit', '-m', 'Synthetic proposal source')
    options = dict(head=git('rev-parse','HEAD'), file='feature.py',
                   source_sha256=hashlib.sha256(source.encode()).hexdigest(), task='Change 41 to 42',
                   output=tmp_path / 'proposal.json', codex=Path('/not-run'),
                   codex_home=tmp_path, opt_in=True)
    messages = []
    def stub(*args, **kwargs):
        messages.append(args[3])
        return json.dumps({'path':'feature.py', 'find':'return 41', 'replacement':'return 42'})
    monkeypatch.setattr(proposal, 'request_choice', stub)
    return repo, source, options, messages


def test_proposes_one_file_without_applying_or_testing(plan):
    repo, source, options, messages = plan
    value = proposal.propose(repo, **options)
    assert value['state'] == 'proposal_only'
    assert not value['qa_passed'] and not value['ready_for_merge']
    assert value['source_sha256'] == options['source_sha256']
    assert '+    return 42' in value['diff']
    assert value['prompt_sha256'] == hashlib.sha256(messages[0].encode()).hexdigest()
    assert 'OUT_OF_SCOPE_DATA' not in messages[0]
    assert (repo / 'feature.py').read_text() == source
    assert json.loads(options['output'].read_text()) == value


@pytest.mark.parametrize(('key','value'), [
    ('opt_in', False), ('file','../feature.py'), ('head','0'*40), ('source_sha256','0'*64),
    ('task','password=fixture-secret'), ('task','a'*751),
])
def test_rejects_wrong_scope_before_dispatch(plan, key, value):
    repo, source, options, messages = plan
    options[key] = value
    with pytest.raises(ExecutionError):
        proposal.propose(repo, **options)
    assert not messages and not options['output'].exists()
    assert (repo / 'feature.py').read_text() == source


def test_never_accepts_other_path_even_if_model_asks(plan, monkeypatch):
    repo, source, options, _ = plan
    monkeypatch.setattr(proposal, 'request_choice',
        lambda *a, **k: '{"path":"other.py","find":"41","replacement":"42"}')
    with pytest.raises(ExecutionError, match='approved file'):
        proposal.propose(repo, **options)
    assert not options['output'].exists()


def test_review_packet_is_pinned_and_never_acts_as_approval(plan):
    repo, source, options, _ = plan
    proposal.propose(repo, **options)
    packet = options['output']
    expected = hashlib.sha256(packet.read_bytes()).hexdigest()
    result = proposal.verify_proposal(repo, packet=packet, packet_sha256=expected)
    assert result['state'] == 'proposal_verified_not_applied'
    assert result['owner_decision'] == 'required' and not result['qa_passed']
    assert (repo / 'feature.py').read_text() == source
    packet.write_bytes(packet.read_bytes() + b' ')
    with pytest.raises(ExecutionError, match='packet hash'):
        proposal.verify_proposal(repo, packet=packet, packet_sha256=expected)


def test_stale_revision_invalidates_verified_proposal(plan):
    repo, _, options, _ = plan
    proposal.propose(repo, **options)
    packet = options['output']
    command = ['git', '-C', str(repo), '-c', 'user.name=Fixture',
               '-c', 'user.email=fixture@example.invalid', '-c', 'core.hooksPath=/dev/null']
    subprocess.run([*command, 'commit', '--allow-empty', '-m', 'Move HEAD'], check=True, capture_output=True)
    with pytest.raises(ExecutionError, match='HEAD differs'):
        proposal.verify_proposal(repo, packet=packet,
            packet_sha256=hashlib.sha256(packet.read_bytes()).hexdigest())
