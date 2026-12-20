"""Explicit synthetic fixture handoff from persisted Hermes approval to local QA."""
from dataclasses import asdict, dataclass
from pathlib import Path
import re
from threading import Lock

from .execution import ExecutionError
from .execution.executor import relative_parts
from .localrun.review import review_context, verify_review
from .localrun.workflow import LocalQaSession, LocalResult, LocalTask, TextEdit
from .taskflow.models import HermesRunSnapshot, OwnerDecision
from .taskflow.service import Taskflow, digest


@dataclass(frozen=True)
class HandoffPin:
    run_id: int
    requirements_id: int
    requirements_sha256: str
    plan_id: int
    plan_sha256: str
    base_commit: str
    proposal_sha256: str

    @property
    def approval_reason(self) -> str:
        return 'offline-handoff-v1 ' + digest(asdict(self))


def pin_handoff(snapshot: HermesRunSnapshot, base_commit: str,
                edits: tuple[TextEdit, ...]) -> HandoffPin:
    """Calculate what the owner must inspect and approve through taskflow."""
    if (type(snapshot) is not HermesRunSnapshot or not isinstance(base_commit, str)
            or not re.fullmatch(r'[0-9a-f]{40}', base_commit)):
        raise ExecutionError('Require a Hermes v2 snapshot and full source SHA')
    requirements = [a for a in snapshot.artifacts if a.type == 'requirements']
    plans = [a for a in snapshot.artifacts if a.type == 'plan']
    if len(requirements) != 1 or len(plans) != 1:
        raise ExecutionError('Require exactly one requirements artifact and one plan')
    req, plan = requirements[0], plans[0]
    for artifact in (req, plan):
        if (artifact.run_id, artifact.task_id) != (snapshot.run_id, snapshot.task_id):
            raise ExecutionError('Artifact belongs to a different task or run')
    if req.artifact_id not in plan.input_artifact_ids or plan.content.requirements != req.content:
        raise ExecutionError('Plan does not consume these requirements')
    # Validate the same edit count, types, paths and size as the downstream QA task.
    LocalTask('proposal', 'Synthetic requirements', 'Synthetic fixture', edits)
    return HandoffPin(snapshot.run_id, req.artifact_id, digest(req.model_dump(mode='json')),
                      plan.artifact_id, digest(plan.model_dump(mode='json')), base_commit,
                      digest([asdict(edit) for edit in edits]))


@dataclass(frozen=True)
class HandoffResult:
    pin: HandoffPin
    qa: LocalResult


class OfflineHermesHandoff:
    """One QA attempt per Hermes run per database, including interrupted attempts."""

    def __init__(self, flow: Taskflow, session: LocalQaSession, *, allowed_paths: frozenset[str]):
        if (flow.mode != 'hermes' or not isinstance(allowed_paths, frozenset) or not allowed_paths
                or any(path != '/'.join(relative_parts(path)) for path in allowed_paths)):
            raise ExecutionError('Require Hermes mode and canonical fixture paths')
        self._flow = flow
        self._session = session
        self._allowed_paths = frozenset(allowed_paths)
        self._lock = Lock()
        self._attempts: dict[int, HandoffResult | None] = {}

    def run(self, pin: HandoffPin, approval: OwnerDecision,
            edits: tuple[TextEdit, ...]) -> HandoffResult:
        if (type(pin) is not HandoffPin or type(approval) is not OwnerDecision
                or approval.decision != 'approve' or approval.reason != pin.approval_reason):
            raise ExecutionError('Require owner approval of the exact handoff')
        # Look up the existing owner command replay without ever applying an
        # unrecorded decision. Read the current snapshot in the same transaction.
        fingerprint = digest({'endpoint': 'owner', **approval.model_dump()})
        with self._lock:
            with self._flow.transaction(write=True):
                saved = self._flow.conn.execute(
                    'SELECT response_json FROM taskflow_commands '
                    'WHERE run_id=? AND key_hash=? AND request_hash=?',
                    (pin.run_id, digest(approval.idempotency_key), fingerprint),
                ).fetchone()
                if saved is None:
                    raise ExecutionError('Owner approval was not recorded')
                approved = self._flow.parse_snapshot(saved['response_json'])
                current = self._flow._snapshot(pin.run_id)
                event = current.timeline[-1] if current.timeline else None
                if (approved != current or current.owner_decision != 'approved'
                        or current.status != 'done' or current.version != approval.expected_version + 1
                        or current.reason != pin.approval_reason
                        or event is None or event.action != 'owner_approve'
                        or event.version != current.version or event.reason != current.reason
                        or pin != pin_handoff(current, pin.base_commit, edits)):
                    raise ExecutionError('Stale or mismatched approved handoff')
                if any(edit.path not in self._allowed_paths for edit in edits):
                    raise ExecutionError('Edit is outside the fixture path allowlist')
                if pin.run_id not in self._attempts:
                    claimed = self._flow.conn.execute(
                        'INSERT INTO taskflow_handoffs(run_id, approval_hash) VALUES(?, ?) '
                        'ON CONFLICT(run_id) DO NOTHING',
                        (pin.run_id, fingerprint),
                    ).rowcount
                    if not claimed:
                        raise ExecutionError('Previous handoff attempt is already recorded in this database')

            if pin.run_id in self._attempts:
                result = self._attempts[pin.run_id]
                if result is None or result.pin != pin or not self._session.is_current(result.qa):
                    raise ExecutionError('Previous handoff attempt has no current evidence')
                return result

            artifact = next(a for a in current.artifacts if a.artifact_id == pin.requirements_id)
            task = LocalTask(
                f'hermes-{pin.run_id}',
                f'{pin.approval_reason}\n\n{artifact.content.model_dump_json()}',
                'Trusted synthetic fixture. Independent code review is required.',
                edits,
            )
            self._attempts[pin.run_id] = None
            # Commit the claim before filesystem work. An interruption leaves
            # the claim in place, even if the result bundle was never written.
            qa = self._session.run(task, expected_base=pin.base_commit)
            with self._flow.transaction(write=True):
                updated = self._flow.conn.execute(
                    'UPDATE taskflow_handoffs SET bundle_id=?, manifest_sha256=? '
                    'WHERE run_id=? AND approval_hash=? AND bundle_id IS NULL',
                    (qa.run_id, qa.manifest_sha256, pin.run_id, fingerprint),
                ).rowcount
                if updated != 1:
                    raise ExecutionError('Handoff claim changed before recording QA evidence')
            result = HandoffResult(pin, qa)
            self._attempts[pin.run_id] = result
            return result

    def review(self, result: HandoffResult, *, receipt: Path | None = None) -> dict:
        """Bind the QA diff for independent review or verify a supplied statement."""
        with self._lock:
            if (self._attempts.get(result.pin.run_id) is not result
                    or not self._session.is_current(result.qa)):
                raise ExecutionError('Require current evidence from this handoff')
            options = dict(allowed_root=self._session.evidence,
                           expected_manifest_sha256=result.qa.manifest_sha256)
            if receipt is None:
                return review_context(result.qa.bundle, **options)
            return verify_review(result.qa.bundle, receipt, **options)
