"""Opt-in Codex-subscription pilot for the fixed inventory fixture.

The child only proposes JSON.  This module is the policy boundary: it never
accepts an API key, never gives the child a repository path, and renders the
only accepted proposal into one deterministic edit before handing off to the
existing localrun executor/QA/review pipeline.
"""
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Protocol

from ..execution import ExecutionError
from .demo import synthetic_session
from ..execution.executor import _no_links
from .codex_transport import request_choice
from .demo import synthetic_session
from .review import review_context
from .workflow import LocalResult, LocalTask, TextEdit


FIXTURE_PATH = 'inventory.py'
FIXTURE_FUNCTION = 'receive'
FIXTURE_REQUIREMENT = 'receive(5, 3) must return 8.'
FIXTURE_RISK = 'Only inventory.py may change in the fixed synthetic repository.'
CHILD_TIMEOUT_SECONDS = 90
_PROPOSAL_KEYS = {'schema_version', 'path', 'function', 'body'}
_PROPOSAL_SCHEMA = {
    'type': 'object', 'additionalProperties': False,
    'required': sorted(_PROPOSAL_KEYS),
    'properties': {'schema_version': {'type': 'integer'}, 'path': {'type': 'string'},
                   'function': {'type': 'string'}, 'body': {'type': 'string'}},
}


class ProposalChild(Protocol):
    def propose(self, prompt: str) -> object:
        """Return the child's structured JSON proposal without changing files."""


@dataclass(frozen=True)
class CodexProposal:
    path: str
    function: str
    body: str

    @classmethod
    def parse(cls, value: object) -> 'CodexProposal':
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except (TypeError, ValueError):
                raise ExecutionError('Codex child output is not JSON') from None
        if not isinstance(value, dict) or set(value) != _PROPOSAL_KEYS:
            raise ExecutionError('Codex child output has the wrong schema')
        if type(value.get('schema_version')) is not int or value['schema_version'] != 1:
            raise ExecutionError('Unsupported Codex proposal schema')
        path, function, body = value.get('path'), value.get('function'), value.get('body')
        if (path != FIXTURE_PATH or function != FIXTURE_FUNCTION or not isinstance(body, str)
                or body != 'return stock + quantity'):
            raise ExecutionError('Codex proposal is outside the fixed inventory allowlist')
        return cls(path, function, body)

    def edit(self) -> TextEdit:
        return TextEdit(self.path, f'def {self.function}(stock, quantity):\n    {self.body}\n')


class CodexSubscriptionChild:
    """Bounded Codex CLI with an explicit trusted binary and login location."""

    def __init__(self, codex: Path, codex_home: Path, scratch: Path,
                 *, timeout_seconds: int = CHILD_TIMEOUT_SECONDS):
        self.codex, self.codex_home, self.scratch = codex, codex_home, scratch
        self.timeout_seconds = timeout_seconds

    def propose(self, prompt: str) -> str:
        return request_choice(self.codex, self.codex_home, self.scratch, prompt,
                              timeout_seconds=self.timeout_seconds, output_schema=_PROPOSAL_SCHEMA)


@dataclass(frozen=True)
class CodexPilotResult:
    qa: LocalResult
    review_binding: dict
    owner_decision: str = 'required'
    ready_for_pr: bool = False
    ready_for_merge: bool = False


def inventory_proposal(child):
    prompt = (f'Propose JSON only for the fixed fixture function {FIXTURE_FUNCTION} in '
              f'{FIXTURE_PATH}. It currently returns stock minus quantity. It must return '
              f'stock plus quantity. Requirement: {FIXTURE_REQUIREMENT}. Do not use tools or '
              'read files. Return JSON with schema_version 1, path inventory.py, function receive, '
              'and only the single Python return statement as body, without indentation.')
    proposal = CodexProposal.parse(child.propose(prompt))
    return proposal


def run_codex_pilot(root: Path, python: str, child: ProposalChild, *, opt_in: bool = False,
                    api_key: str | None = None) -> CodexPilotResult:
    """Run one explicitly opted-in, fixed-fixture Codex proposal through localrun."""
    if opt_in is not True:
        raise ExecutionError('Codex pilot requires explicit opt-in')
    if api_key is not None:
        raise ExecutionError('Codex pilot accepts no API key; use the Codex subscription')
    if not hasattr(child, 'propose'):
        raise ExecutionError('Codex child must provide a read-only propose method')
    root = Path(root).absolute()
    _no_links(root)
    if root.exists():
        raise ExecutionError('Use a new synthetic fixture directory')
    proposal = inventory_proposal(child)
    task = LocalTask('codex-inventory-pilot', FIXTURE_REQUIREMENT, FIXTURE_RISK, (proposal.edit(),))
    session = synthetic_session(root, python)
    result = session.run(task)
    if result.state != 'awaiting_review' or not result.qa_passed or not session.is_current(result):
        raise ExecutionError('Codex pilot did not produce passing QA evidence')
    binding = review_context(result.bundle, allowed_root=session.evidence,
                             expected_manifest_sha256=result.manifest_sha256)
    return CodexPilotResult(result, binding)
