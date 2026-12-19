"""The reviewer CLI only validates statements against saved fixture evidence."""
import hashlib
import json
from pathlib import Path
import shutil

import pytest

from backend.app.localrun.__main__ import main


EXAMPLES = Path(__file__).resolve().parents[1] / 'docs' / 'local-run-examples'


def prepare(root, name):
    bundle = root / name
    shutil.copytree(EXAMPLES / name, bundle)
    sha = hashlib.sha256((bundle / 'manifest.json').read_bytes()).hexdigest()
    return bundle, ['--root', str(root), '--bundle', str(bundle), '--manifest-sha256', sha]


@pytest.fixture
def handoff(tmp_path, capsys):
    bundle, flags = prepare(tmp_path, 'passing')
    assert main(['review-context', *flags]) == 0
    binding = json.loads(capsys.readouterr().out)
    receipt = tmp_path / 'receipt.json'
    data = dict(schema_version=1, binding=binding, reviewer='separate-fixture-reviewer',
                verdict='approved', rationale='Reviewed requirements, diff and test evidence.')
    receipt.write_text(json.dumps(data), encoding='utf-8')
    return bundle, ['review-verify', *flags, '--receipt', str(receipt)], receipt, data


def test_approval_only_binds_exact_saved_artifacts(handoff, capsys):
    bundle, args, _, data = handoff
    assert main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result['binding'] == data['binding']
    assert result['binding']['diff_sha256'] == hashlib.sha256(
        (bundle / 'changes.diff').read_bytes()).hexdigest()
    assert result['binding']['qa_report_sha256'] == hashlib.sha256(
        (bundle / 'qa-report.json').read_bytes()).hexdigest()
    assert result['verdict'] == 'approved'
    assert all(result[k] is False for k in (
        'reviewer_authenticated', 'reviewer_independence_verified',
        'current_source_verified', 'ready_for_pr', 'ready_for_merge'))
    assert result['owner_approval'] == 'required'
    assert 'rationale' not in result


@pytest.mark.parametrize('verdict', ['changes_requested', 'rejected'])
def test_valid_nonapproval_stops_the_cli(handoff, capsys, verdict):
    _, args, receipt, data = handoff
    receipt.write_text(json.dumps({**data, 'verdict': verdict}), encoding='utf-8')
    assert main(args) == 1
    assert json.loads(capsys.readouterr().out)['verdict'] == verdict


@pytest.mark.parametrize('field', ['diff_sha256', 'qa_report_sha256', 'manifest_sha256', 'head'])
def test_stale_receipt_is_not_approval(handoff, capsys, field):
    _, args, receipt, data = handoff
    data['binding'][field] = '0' * len(data['binding'][field])
    receipt.write_text(json.dumps(data), encoding='utf-8')
    assert main(args) == 2
    assert not json.loads(capsys.readouterr().out)['ready_for_pr']


def test_tampered_diff_and_self_rehashed_manifest_are_rejected(handoff):
    bundle, args, _, _ = handoff
    diff = bundle / 'changes.diff'
    diff.write_bytes(diff.read_bytes() + b'\ntampered')
    assert main(args) == 2
    path = bundle / 'manifest.json'
    manifest = json.loads(path.read_bytes())
    manifest['files']['changes.diff'] = {
        'bytes': diff.stat().st_size, 'sha256': hashlib.sha256(diff.read_bytes()).hexdigest()}
    path.write_text(json.dumps(manifest), encoding='utf-8')
    assert main(args) == 2


def test_failed_qa_has_no_review_context(tmp_path):
    _, flags = prepare(tmp_path, 'failing')
    assert main(['review-context', *flags]) == 2


def test_duplicate_fields_and_links_are_rejected(handoff, tmp_path):
    _, args, receipt, _ = handoff
    text = receipt.read_text(encoding='utf-8')
    receipt.write_text('{"verdict": "approved", ' + text[1:], encoding='utf-8')
    assert main(args) == 2
    symlink = tmp_path / 'receipt-link.json'
    try:
        symlink.symlink_to(receipt)
    except (OSError, NotImplementedError):
        pytest.skip('symlink creation unavailable')
    assert main([*args[:-1], str(symlink)]) == 2
