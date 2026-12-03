"""End-to-end role rehearsal on the built-in inventory fixture."""
import signal
import threading

from ..execution import ExecutionError
from .delivery import LocalDeliveryPlan, run_delivery
from .demo import synthetic_session
from .review import review_context, verify_review
from .workflow import LocalTask, TextEdit, _json_bytes, _load_bundle, _write


SCENARIOS = ('repair', 'exhausted', 'infrastructure', 'cancelled',
             'unapproved', 'diff-mismatch', 'review-mismatch', 'manual')
CRITERION = 'receive(5, 3) must return 8.'
RISK = 'Only inventory.py may change in the synthetic repository.'


def _revision(expression, path='inventory.py'):
    return LocalTask('turnkey-inventory', CRITERION, RISK, (
        TextEdit(path, f'def receive(stock, quantity):\n    return {expression}\n'),
    ))


def _proves_failure(report):
    pytest = next(check for check in report['checks'] if check['command_id'] == 'pytest')
    return 'FAILED test_inventory.py::test_receive' in pytest['stdout']


def _review_fixture(contents, report, binding, scenario):
    """Apply a separate fixture review rule to the actual packaged files."""
    diff = contents['changes.diff'].decode('utf-8')
    changes = [line for line in diff.splitlines()
               if line.startswith(('+', '-')) and not line.startswith(('+++', '---'))]
    approved = (
        CRITERION.encode() in contents['requirements.md']
        and RISK.encode() in contents['requirements.md']
        and report['qa_passed']
        and [line for line in diff.splitlines() if line.startswith('diff --git ')]
        == ['diff --git a/inventory.py b/inventory.py']
        and changes == ['-    return stock - quantity', '+    return stock + quantity']
    )
    if scenario == 'review-mismatch':
        binding = {**binding, 'diff_sha256': '0' * 64}
    if scenario == 'manual':
        approved = False
    return {
        'schema_version': 1,
        'binding': binding,
        'reviewer': 'inventory fixture reviewer',
        'verdict': 'approved' if approved else 'changes_requested',
        'rationale': (
            'The inventory-only diff implements addition and its acceptance test passed.'
            if approved else 'The fixture requires a human decision before accepting this change.'
        ),
    }


def _run(root, python, scenario, cancel):
    session = synthetic_session(root, python, collection_error=scenario == 'infrastructure')
    increments = (' + 1', ' + 2', ' + 3') if scenario == 'exhausted' else (' + 1', '')
    approved = tuple(_revision('stock + quantity' + increment) for increment in increments)
    decisions = []

    def developer(index, feedback):
        item = {'attempt': index + 1}
        if feedback is not None:
            manifest_sha, report = feedback
            check = next(check for check in report['checks'] if check['command_id'] == 'pytest')
            item['qa_feedback'] = {
                'manifest_sha256': manifest_sha, 'criterion': CRITERION,
                'exit_code': check['exit_code'], 'stdout': check['stdout'],
            }
        decisions.append(item)
        if scenario == 'cancelled':
            cancel.set()
        if scenario == 'unapproved':
            return _revision('stock + quantity', 'test_inventory.py')
        return approved[index]

    delivery = run_delivery(session, LocalDeliveryPlan(approved), cancel=cancel,
                            select_revision=developer, proves_failure=_proves_failure)
    value = {
        'scope': 'synthetic_role_fixtures', 'analyst': {'criterion': CRITERION, 'constraints': RISK},
        'developer': decisions, 'state': delivery.state, 'decision': 'manual_required',
        'owner_approval': 'required', 'ready_for_pr': False, 'ready_for_merge': False,
        'attempts': [
            {'state': item.state, 'bundle': str(item.bundle.relative_to(root)),
             'manifest_sha256': item.manifest_sha256, 'qa_passed': item.qa_passed}
            for item in delivery.attempts
        ],
    }
    if cancel.is_set():
        return {**value, 'state': 'cancelled'}
    if delivery.state != 'awaiting_review':
        return value
    result = delivery.attempts[-1]
    options = dict(allowed_root=session.evidence, expected_manifest_sha256=result.manifest_sha256)
    if scenario == 'diff-mismatch':
        with (result.bundle / 'changes.diff').open('ab') as stream:
            stream.write(b'fixture alteration after QA\n')
    try:
        if not session.is_current(result):
            return {**value, 'state': 'evidence_mismatch'}
        _, contents, report = _load_bundle(result.bundle, **options)
        binding = review_context(result.bundle, **options)
        statement = _review_fixture(contents, report, binding, scenario)
        receipt = session.evidence / f'{result.run_id}-review.json'
        _write(receipt, _json_bytes(statement))
        review = verify_review(result.bundle, receipt, **options)
        if not session.is_current(result):
            return {**value, 'state': 'evidence_mismatch'}
    except (ExecutionError, OSError):
        return {**value, 'state': 'review_blocked'}
    if cancel.is_set():
        return {**value, 'state': 'cancelled'}
    return {**value, 'state': 'reviewed', 'review': review, 'receipt': str(receipt.relative_to(root)),
            'decision': 'awaiting_owner' if review['verdict'] == 'approved' else 'manual_required'}


def run_turnkey(root, python, scenario):
    cancel = threading.Event()

    def stop(signum, frame):
        cancel.set()

    previous = signal.signal(signal.SIGINT, stop)
    try:
        return _run(root.absolute(), python, scenario, cancel)
    finally:
        signal.signal(signal.SIGINT, previous)
