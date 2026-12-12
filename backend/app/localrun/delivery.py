"""Bounded QA retries on preapproved, complete text revisions of a trusted fixture."""
from dataclasses import dataclass
import threading

from ..execution import ExecutionError
from ..execution.executor import SourceBaseChanged
from .workflow import LocalQaSession, LocalResult, LocalTask, _load_bundle


@dataclass(frozen=True)
class LocalDeliveryPlan:
    revisions: tuple[LocalTask, ...]

    def __post_init__(self):
        if (type(self.revisions) is not tuple or not 1 <= len(self.revisions) <= 3
                or any(type(task) is not LocalTask for task in self.revisions)):
            raise ExecutionError('Approve between one and three complete revisions')
        initial = self.revisions[0]
        binding = (initial.task_id, initial.requirements, initial.risks)
        paths = {edit.path for edit in initial.edits}
        seen = set()
        for task in self.revisions:
            if (task.task_id, task.requirements, task.risks) != binding or {e.path for e in task.edits} != paths:
                raise ExecutionError('Revisions must preserve the task, constraints and exact approved paths')
            changes = frozenset(task.edits)
            if changes in seen:
                raise ExecutionError('Repeated revisions are not allowed')
            seen.add(changes)

    @classmethod
    def from_dict(cls, data):
        if (type(data) is not dict or set(data) != {'revisions'}
                or type(data['revisions']) is not list or not 1 <= len(data['revisions']) <= 3):
            raise ExecutionError('Invalid delivery plan document')
        return cls(tuple(LocalTask.from_dict(task) for task in data['revisions']))


@dataclass(frozen=True)
class LocalDeliveryResult:
    state: str
    attempts: tuple[LocalResult, ...]


def _retryable(report):
    """Only a normal pytest test failure; no retry for infra, Django or evidence failures."""
    if report['blockers'] != ['required_checks_not_passed']:
        return False
    return all(
        (check['outcome'] == 'exited' and type(check['exit_code']) is int
         and check['exit_code'] == 1 and check.get('output_truncated') is False)
        if check['command_id'] == 'pytest' else check['passed']
        for check in report['checks']
    )


def run_delivery(session: LocalQaSession, plan: LocalDeliveryPlan, *, cancel=None,
                 select_revision=None, proves_failure=None):
    """Try approved revisions against the same HEAD, preserving each QA artifact.

    This transports no model messages, creates no new edits or review verdict,
    and grants no permission to publish. Never reuse a changed worktree.
    """
    if type(plan) is not LocalDeliveryPlan:
        raise ExecutionError('Use a validated delivery plan')
    cancel = cancel or threading.Event()
    attempts = []
    expected_base = None
    feedback = None
    for task in plan.revisions:
        if cancel.is_set():
            return LocalDeliveryResult('cancelled', tuple(attempts))
        if expected_base is not None and not session.is_current(attempts[-1]):
            return LocalDeliveryResult('stale', tuple(attempts))
        if select_revision is not None:
            if select_revision(len(attempts), feedback) != task:
                return LocalDeliveryResult('unapproved_revision', tuple(attempts))
            if cancel.is_set():
                return LocalDeliveryResult('cancelled', tuple(attempts))
        try:
            result = session.run(task, cancel=cancel, expected_base=expected_base)
        except SourceBaseChanged:
            return LocalDeliveryResult('stale', tuple(attempts))
        attempts.append(result)
        expected_base = result.workspace.base_commit
        if cancel.is_set() or result.state == 'cancelled':
            return LocalDeliveryResult('cancelled', tuple(attempts))
        if result.state == 'stale' or not session.is_current(result):
            return LocalDeliveryResult('stale', tuple(attempts))
        if result.state != 'qa_failed':
            return LocalDeliveryResult(result.state, tuple(attempts))
        _, _, report = _load_bundle(result.bundle, allowed_root=session.evidence,
                                    expected_manifest_sha256=result.manifest_sha256)
        if not _retryable(report) or (proves_failure is not None and not proves_failure(report)):
            return LocalDeliveryResult('qa_blocked', tuple(attempts))
        feedback = result.manifest_sha256, report
    return LocalDeliveryResult('repair_exhausted', tuple(attempts))
