"""Explicit trusted workspace CLI. No .env, credential discovery or HTTP startup."""
import argparse
import json
from pathlib import Path

from ..execution import ExecutionError, OfflineExecutor
from ..execution.executor import _within
from ..qa import python_commands
from .codex_proposal import propose, verify_proposal
from .codex_pilot import CodexSubscriptionChild, run_codex_pilot
from .delivery import LocalDeliveryPlan, run_delivery
from .review import review_context, verify_review
from .turnkey import SCENARIOS, run_turnkey
from .workflow import LocalQaSession, LocalTask, _decode, _read, verify_bundle


def main(argv=None):
    parser = argparse.ArgumentParser(description='Локальный fixture-прогон и пакет для ревью')
    sub = parser.add_subparsers(dest='action', required=True)
    run = sub.add_parser('run', help='Изменения доверенного fixture → настоящий QA → запрос ревью')
    deliver = sub.add_parser('deliver', help='До трёх согласованных ревизий → QA → запрос ревью')
    for command in (run, deliver):
        for name in ('root', 'repository', 'pool', 'evidence', 'plan', 'python'):
            command.add_argument('--' + name, required=True)
        command.add_argument('--django-settings', default=None)
    check = sub.add_parser('verify', help='Проверить целостность пакета, не разрешение на PR')
    check.add_argument('--root', required=True)
    check.add_argument('--bundle', required=True)
    context = sub.add_parser('review-context', help='Получить привязку к проверенному пакету QA')
    receipt = sub.add_parser('review-verify', help='Проверить письменный вердикт, не право на публикацию')
    for command in (context, receipt):
        command.add_argument('--root', required=True)
        command.add_argument('--bundle', required=True)
        command.add_argument('--manifest-sha256', required=True)
    receipt.add_argument('--receipt', required=True)
    turnkey = sub.add_parser('turnkey', help='Синтетический цикл ролей с QA и связанным вердиктом')
    turnkey.add_argument('--root', required=True, help='Новый каталог с существующим родителем')
    turnkey.add_argument('--python', required=True, help='Доверенный interpreter с pytest и Django')
    turnkey.add_argument('--scenario', choices=SCENARIOS, default='repair')
    pilot = sub.add_parser('codex-pilot', help='Opt-in Codex subscription pilot (synthetic inventory only)')
    for name in ('root', 'python', 'codex', 'codex-home'):
        pilot.add_argument('--' + name, required=True)
    pilot.add_argument('--allow-chatgpt-request', action='store_true', required=True)
    draft = sub.add_parser('codex-propose', help='Propose a change to one approved committed file; never apply it')
    for name in ('repository', 'head', 'file', 'source-sha256', 'task', 'output', 'codex', 'codex-home'):
        draft.add_argument('--' + name, required=True)
    draft.add_argument('--allow-chatgpt-request', action='store_true', required=True)
    inspect = sub.add_parser('verify-codex-proposal', help='Verify artifact and current Git base without applying')
    for name in ('repository', 'packet', 'packet-sha256'):
        inspect.add_argument('--' + name, required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == 'verify-codex-proposal':
            value = verify_proposal(Path(args.repository), packet=Path(args.packet),
                                    packet_sha256=args.packet_sha256)
            print(json.dumps(value, ensure_ascii=True))
            return 0
        if args.action == 'codex-propose':
            value = propose(Path(args.repository), head=args.head, file=args.file,
                            source_sha256=args.source_sha256, task=args.task,
                            output=Path(args.output), codex=Path(args.codex),
                            codex_home=Path(args.codex_home), opt_in=args.allow_chatgpt_request)
            print(json.dumps({k: v for k, v in value.items() if k != 'diff'}, ensure_ascii=True))
            return 0
        if args.action == 'codex-pilot':
            root = Path(args.root).absolute()
            child = CodexSubscriptionChild(Path(args.codex), Path(args.codex_home), root.parent)
            pilot_result = run_codex_pilot(root, args.python, child, opt_in=args.allow_chatgpt_request)
            qa = pilot_result.qa
            print(json.dumps({'scope': 'synthetic_codex_pilot', 'state': qa.state,
                'bundle': str(qa.bundle.relative_to(root)), 'qa_passed': qa.qa_passed,
                'manifest_sha256': qa.manifest_sha256, 'review_binding': pilot_result.review_binding,
                'independent_review': 'required', 'owner_decision': pilot_result.owner_decision,
                'ready_for_pr': False, 'ready_for_merge': False}, ensure_ascii=True))
            return 0
        if args.action == 'turnkey':
            value = run_turnkey(Path(args.root), args.python, args.scenario)
            print(json.dumps(value, ensure_ascii=True))
            return 0 if value['decision'] == 'awaiting_owner' else 1
        if args.action in ('review-context', 'review-verify'):
            bundle, root = Path(args.bundle), Path(args.root)
            options = dict(allowed_root=root, expected_manifest_sha256=args.manifest_sha256)
            if args.action == 'review-context':
                print(json.dumps(review_context(bundle, **options), ensure_ascii=True))
                return 0
            value = verify_review(bundle, Path(args.receipt), **options)
            print(json.dumps(value, ensure_ascii=True))
            return 0 if value['verdict'] == 'approved' else 1
        if args.action == 'verify':
            value = verify_bundle(Path(args.bundle), allowed_root=Path(args.root))
            print(json.dumps(value, ensure_ascii=True))
            return 0
        root = Path(args.root).absolute()
        plan = Path(args.plan).absolute()
        _within(plan, root)
        document = _decode(_read(plan, 8 * 1024 * 1024))
        task = (LocalDeliveryPlan.from_dict(document) if args.action == 'deliver'
                else LocalTask.from_dict(document))
        executor = OfflineExecutor(allowed_root=root, repository=Path(args.repository),
            pool=Path(args.pool), commands=python_commands(args.python, django_settings=args.django_settings))
        session = LocalQaSession(executor, django=args.django_settings is not None,
                                 evidence_directory=Path(args.evidence))
        if args.action == 'deliver':
            delivery = run_delivery(session, task)
            print(json.dumps({'scope': 'trusted_local_fixture', 'state': delivery.state,
                'attempts': [{'state': item.state, 'run_id': item.run_id,
                    'workspace_id': item.workspace.id, 'bundle': str(item.bundle.relative_to(root)),
                    'manifest_sha256': item.manifest_sha256, 'qa_passed': item.qa_passed}
                    for item in delivery.attempts],
                'independent_review': 'required', 'ready_for_pr': False, 'ready_for_merge': False},
                ensure_ascii=True))
            return 0 if delivery.state == 'awaiting_review' else 1
        result = session.run(task)
        print(json.dumps({'run_id': result.run_id, 'workspace_id': result.workspace.id,
            'branch': result.workspace.branch, 'bundle': str(result.bundle.relative_to(root)),
            'state': result.state, 'qa_passed': result.qa_passed,
            'manifest_sha256': result.manifest_sha256, 'ready_for_pr': False, 'ready_for_merge': False}, ensure_ascii=True))
        return 0 if result.state == 'awaiting_review' else 1
    except (ExecutionError, OSError, ValueError, TypeError, RecursionError):
        print(json.dumps({'error': 'local_workflow_failed', 'ready_for_pr': False, 'ready_for_merge': False}))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
