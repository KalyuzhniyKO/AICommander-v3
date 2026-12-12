"""Validate an offline reviewer statement against a pinned passing QA bundle.

A statement is not an authenticated identity, signature, freshness check of
the live worktree, or permission to publish. This module never runs code.
"""
from pathlib import Path
import re

from ..execution import ExecutionError
from ..execution.executor import _within
from .workflow import _decode, _load_bundle, _read, _text


_RECEIPT_FIELDS = {'schema_version', 'binding', 'reviewer', 'verdict', 'rationale'}
_VERDICTS = {'approved', 'changes_requested', 'rejected'}


def review_context(bundle: Path, *, allowed_root: Path, expected_manifest_sha256: str):
    """Return a minimal binding for the exact artifacts an external reviewer reads."""
    if not isinstance(expected_manifest_sha256, str) or not re.fullmatch(
            r'[0-9a-f]{64}', expected_manifest_sha256):
        raise ExecutionError('Require a manifest SHA-256 obtained from the trusted run')
    verified, _, _ = _load_bundle(bundle, allowed_root=allowed_root,
                                  expected_manifest_sha256=expected_manifest_sha256)
    manifest = verified['manifest']
    if manifest['state'] != 'awaiting_review':
        raise ExecutionError('Only a passing QA handoff may be reviewed')
    return {
        'run_id': manifest['run_id'],
        'workspace_id': manifest['workspace_id'],
        'base_commit': manifest['base_commit'],
        'head': manifest['head'],
        'manifest_sha256': verified['manifest_sha256'],
        'requirements_sha256': manifest['files']['requirements.md']['sha256'],
        'diff_sha256': manifest['files']['changes.diff']['sha256'],
        'qa_report_sha256': manifest['files']['qa-report.json']['sha256'],
    }


def verify_review(bundle: Path, receipt: Path, *, allowed_root: Path,
                  expected_manifest_sha256: str):
    """Check shape and artifact identity; never authenticate a reviewer."""
    root, path = Path(allowed_root).absolute(), Path(receipt).absolute()
    _within(path, root)
    try:
        value = _decode(_read(path, 16 * 1024))
        if (type(value) is not dict or set(value) != _RECEIPT_FIELDS
                or type(value['schema_version']) is not int or value['schema_version'] != 1
                or type(value['verdict']) is not str or value['verdict'] not in _VERDICTS):
            raise ExecutionError('Invalid local review receipt')
        for key, limit in (('reviewer', 128), ('rationale', 8192)):
            _text(value[key], limit)
            if not value[key].strip():
                raise ExecutionError('A review requires a named reviewer and rationale')
        binding = review_context(bundle, allowed_root=root,
                                 expected_manifest_sha256=expected_manifest_sha256)
        if type(value['binding']) is not dict or value['binding'] != binding:
            raise ExecutionError('Review receipt belongs to different evidence')
        return {
            'scope': 'offline_review_statement',
            'binding': binding,
            'verdict': value['verdict'],
            'integrity_valid': True,
            'reviewer_authenticated': False,
            'reviewer_independence_verified': False,
            'current_source_verified': False,
            'owner_approval': 'required',
            'ready_for_pr': False,
            'ready_for_merge': False,
        }
    except (OSError, ValueError, TypeError, UnicodeError, RecursionError):
        raise ExecutionError('Invalid local review receipt') from None
