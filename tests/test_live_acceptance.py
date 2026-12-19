"""The live acceptance harness is tested with fixtures; these are not live evidence."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from backend.app.budgets.runtime import RuntimeSpend, SpendDenied
from backend.app.config import Settings
from backend.app.providers.omniroute import OmniRouteConfig
from backend.app.storage.db import connect
from backend.app.taskflow.hermes import HermesDirector, HermesPreflightError
from backend.app.taskflow.hermes_config import HermesConfig
from backend.app.taskflow.live_acceptance import check_configuration, run_acceptance
from backend.app.taskflow.ports import UncertainOperation
from backend.app.taskflow.service import FlowError
from test_hermes_taskflow import FixtureRPC, fixture_director, prepare, step


@pytest.fixture
def settings(tmp_path):
    now=time.time_ns()//1_000_000
    path=tmp_path/'policy.json'
    path.write_text(json.dumps({'schema_version':1,'verified_at_ms':now-1000,'valid_until_ms':now+86399000,
        'routes':[{'provider':'omniroute','base_url':'https://gateway.invalid','model_id':'synthetic/model',
                   'roles':['analyst','architect','developer','reviewer'],'account_sha256':sha256(b'fixture-private-key').hexdigest(),
                   'tariff':{'input_micro_usd_per_million':0,'output_micro_usd_per_million':0},
                   'fixed_route_verified':True,'billing_categories_verified':True,'provider_caps_verified':True}]}))
    return Settings(spend_policy_file=str(path),omniroute=OmniRouteConfig(enabled=True,base_url='https://gateway.invalid',api_key='fixture-private-key'))



def test_acceptance_runs_both_chains_reopens_in_fresh_process_and_limits_steps(tmp_path, settings):
    rpc=FixtureRPC()
    events=run_acceptance(fixture_director(rpc),tmp_path,settings)
    assert len(rpc.calls)==8
    completed=[e for e in events if e['check']=='pipeline_complete']
    assert [e['architect'] for e in completed]==[False,True]
    assert all(e['separate_process_reopen'] and e['replay_without_credentials'] for e in completed)
    assert events[-1]['resume_rejected'] and events[-1]['operations']==1


def test_failed_role_stops_acceptance_without_retry_or_next_role(tmp_path, settings):
    class FailedRPC(FixtureRPC):
        def __call__(self,config,payload,cancelled):
            self.calls.append(payload)
            raise RuntimeError('synthetic provider failure')
    rpc=FailedRPC()
    with pytest.raises(AssertionError,match='Role did not complete'):
        run_acceptance(fixture_director(rpc),tmp_path,settings)
    assert len(rpc.calls)==1


def test_existing_database_is_never_reused_or_overwritten(tmp_path, settings):
    path=tmp_path/'acceptance.sqlite3'
    path.write_bytes(b'existing data')
    with pytest.raises(ValueError,match='must be new'):
        run_acceptance(fixture_director(),tmp_path,settings)
    assert path.read_bytes()==b'existing data'


def test_cli_requires_explicit_opt_in_and_suppresses_input_credentials():
    command=[sys.executable,'-m','backend.app.taskflow.live_acceptance']
    result=subprocess.run(command,input='{}',text=True,capture_output=True,timeout=10)
    assert result.returncode==2
    result=subprocess.run(command+['--allow-inference'],input=json.dumps({'api_key':'private-test-credential'}),text=True,capture_output=True,timeout=10)
    assert result.returncode==1
    assert 'private-test-credential' not in result.stdout+result.stderr
    assert json.loads(result.stdout)['bridge_calls']==0


def test_acceptance_invariants_cannot_be_disabled_with_python_optimization():
    result=subprocess.run([sys.executable,'-O','-c',
        'from backend.app.taskflow.live_acceptance import _require; _require(False)'],
        text=True,capture_output=True,timeout=10)
    assert result.returncode==1
    assert 'Acceptance invariant failed' in result.stderr


def test_missing_policy_never_dispatches(tmp_path):
    rpc=FixtureRPC()
    with pytest.raises(Exception,match='pricing_policy_unavailable'):
        run_acceptance(fixture_director(rpc),tmp_path,Settings())
    assert rpc.calls == []


def test_unknown_stops_once_and_retains_financial_evidence(tmp_path, settings):
    class UnknownRPC(FixtureRPC):
        def __call__(self,*args):
            self.calls.append(args)
            raise UncertainOperation('synthetic')
    rpc=UnknownRPC()
    with pytest.raises(Exception):
        run_acceptance(fixture_director(rpc),tmp_path,settings)
    assert len(rpc.calls)==1
    conn=connect(tmp_path/'acceptance.sqlite3')
    try:
        assert conn.execute('SELECT state FROM spend_permissions').fetchone()[0]=='unknown'
        assert conn.execute('SELECT COUNT(*) FROM budget_requests').fetchone()[0]==3
    finally:conn.close()
    with pytest.raises(ValueError,match='must be new'):
        run_acceptance(fixture_director(rpc),tmp_path,settings)
    assert len(rpc.calls)==1


def test_unverified_price_never_becomes_free(tmp_path, settings):
    p=Path(settings.spend_policy_file);doc=json.loads(p.read_text());doc['routes'][0]['tariff']=None;p.write_text(json.dumps(doc))
    rpc=FixtureRPC()
    with pytest.raises(Exception,match='pricing_unknown'):
        run_acceptance(fixture_director(rpc),tmp_path,settings)
    assert rpc.calls==[]


def paid_policy(settings):
    p=Path(settings.spend_policy_file);doc=json.loads(p.read_text())
    doc.update(global_ceiling_micro_usd=10000,project_ceiling_micro_usd=10000,task_ceiling_micro_usd=10000)
    doc['routes'][0]['tariff']={'input_micro_usd_per_million':0,'output_micro_usd_per_million':0,'request_micro_usd':10}
    p.write_text(json.dumps(doc))


def test_paid_route_requires_explicit_ceiling_before_dispatch(tmp_path,settings):
    paid_policy(settings);rpc=FixtureRPC()
    with pytest.raises(SpendDenied, match='paid_approval_required'):
        run_acceptance(fixture_director(rpc),tmp_path,settings)
    assert rpc.calls==[]


def test_paid_ceiling_is_shared_across_chains_and_unknown_cost_stays_null(tmp_path,settings):
    paid_policy(settings);rpc=FixtureRPC()
    run_acceptance(fixture_director(rpc),tmp_path,settings,approved_micro_usd=80)
    conn=connect(tmp_path/'acceptance.sqlite3')
    try:
        account=RuntimeSpend(conn,settings).status()['accounts'][0]
        assert account['budget_committed_micro_usd']==80
        assert account['reported_cost_micro_usd'] is None
        assert account['dispatches_claimed']==8
        assert conn.execute("SELECT COUNT(*) FROM spend_approvals WHERE scope_id='runtime.global'").fetchone()[0]==1
    finally:conn.close()


@pytest.mark.parametrize(
    ('policy_override', 'approved', 'expected'),
    [
        ({}, 79, 'acceptance_budget_insufficient'),
        ({'period_seconds': 1}, 80, 'acceptance_time_limit'),
        ({'period_seconds': 8 * 60 - 1}, 80, 'acceptance_time_limit'),
        ({'task_ceiling_micro_usd': 79}, 80, 'server_ceiling_exceeded'),
        ({'max_requests': 7}, 80, 'acceptance_request_limit'),
        ({'max_total_tokens': 8 * (65536 + 256) - 1}, 80, 'acceptance_token_limit'),
    ],
)
def test_insufficient_whole_run_capacity_never_dispatches(tmp_path, settings, policy_override, approved, expected):
    paid_policy(settings)
    path = Path(settings.spend_policy_file)
    doc = json.loads(path.read_text())
    doc.update(policy_override)
    path.write_text(json.dumps(doc))
    rpc = FixtureRPC()
    with pytest.raises(SpendDenied, match=expected):
        check_configuration(fixture_director(rpc), settings, approved_micro_usd=approved)
    assert not (tmp_path / 'acceptance.sqlite3').exists()
    with pytest.raises(SpendDenied, match=expected):
        run_acceptance(fixture_director(rpc), tmp_path, settings, approved_micro_usd=approved)
    assert rpc.calls == []
    with closing(connect(tmp_path / 'acceptance.sqlite3')) as conn:
        assert conn.execute('SELECT COUNT(*) FROM spend_permissions').fetchone()[0] == 0
        assert conn.execute('SELECT COUNT(*) FROM spend_approvals').fetchone()[0] == 0


@pytest.mark.skipif(os.name != 'posix', reason='Hermes bridge uses a POSIX runtime')
def test_check_only_cli_validates_locally_without_an_sdk_launch_or_database(tmp_path, settings):
    source = tmp_path / 'fixture-sdk'
    (source / 'tools').mkdir(parents=True)
    for name in ('delegate_tool.py', 'delegation_output_schema.py'):
        (source / 'tools' / name).touch()
    marker = tmp_path / 'sdk-was-started'
    (source / 'run_agent.py').write_text(f'from pathlib import Path\nPath({str(marker)!r}).touch()\n')
    payload = json.dumps({
        'python': sys.executable, 'source': str(source), 'expected_commit': 'f' * 40,
        'model': 'synthetic/model', 'base_url': 'https://gateway.invalid',
        'api_key': 'fixture-private-key',
    })
    command = [sys.executable, '-m', 'backend.app.taskflow.live_acceptance', '--check-only']
    before = set(tmp_path.iterdir())
    for options, exit_code, code in (
        (['--spend-policy', settings.spend_policy_file], 0, None),
        ([], 1, 'pricing_policy_unavailable'),
    ):
        result = subprocess.run(command + options, input=payload, text=True, capture_output=True, timeout=10)
        assert result.returncode == exit_code, result.stdout
        assert 'fixture-private-key' not in result.stdout + result.stderr
        output = json.loads(result.stdout)
        assert output['bridge_calls'] == 0
        if exit_code:
            assert output['code'] == code
        else:
            assert output == {'check': 'acceptance_config', 'passed': True,
                              'scope': 'local_configuration_only', 'planned_bridge_calls': 8,
                              'bridge_calls': 0, 'live_verified': False}
    assert set(tmp_path.iterdir()) == before
    assert not marker.exists()


def test_policy_must_cover_all_eight_timeouts(tmp_path, settings, monkeypatch):
    path = Path(settings.spend_policy_file)
    doc = json.loads(path.read_text())
    now = doc['verified_at_ms'] + 1000
    monkeypatch.setattr(time, 'time_ns', lambda: now * 1_000_000)
    doc.update(period_seconds=480, valid_until_ms=now + 480_000)
    path.write_text(json.dumps(doc))
    rpc = FixtureRPC()
    check_configuration(fixture_director(rpc), settings)
    doc['valid_until_ms'] -= 1
    path.write_text(json.dumps(doc))
    with pytest.raises(SpendDenied, match='pricing_evidence_expiring'):
        check_configuration(fixture_director(rpc), settings)
    with pytest.raises(SpendDenied, match='pricing_evidence_expiring'):
        run_acceptance(fixture_director(rpc), tmp_path, settings)
    assert rpc.calls == []


@pytest.mark.parametrize(('step', 'field', 'value'), [
    (1, 'cost', '0.000011'), (8, 'cost', '0.000011'),
    (8, 'prompt_tokens', 65537), (8, 'completion_tokens', 257),
])
def test_overrun_stops_even_on_last_step(tmp_path, settings, step, field, value):
    paid_policy(settings)
    path = Path(settings.spend_policy_file)
    doc = json.loads(path.read_text())
    doc['routes'][0]['reported_cost_unit'] = 'usd'
    path.write_text(json.dumps(doc))

    class MeteredRPC(FixtureRPC):
        def __call__(self, *args):
            response = super().__call__(*args)
            response['usage'] = dict(prompt_tokens=100, completion_tokens=12, cost='0.000010')
            if len(self.calls) == step:
                response['usage'][field] = value
            return response

    rpc = MeteredRPC()
    events = []
    with pytest.raises(SpendDenied, match='usage_overrun'):
        run_acceptance(fixture_director(rpc), tmp_path, settings, events.append, approved_micro_usd=80)
    assert len(rpc.calls) == step
    assert all(event['check'] != 'max_steps' for event in events)
    with closing(connect(tmp_path / 'acceptance.sqlite3')) as conn:
        assert conn.execute("SELECT overrun FROM budget_accounts WHERE id='runtime.global'").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM spend_permissions WHERE state='completed'").fetchone()[0] == step


def test_valid_policy_replacement_cannot_change_a_running_chain(tmp_path, settings):
    path = Path(settings.spend_policy_file)

    class ReplacePolicyRPC(FixtureRPC):
        def __call__(self, *args):
            response = super().__call__(*args)
            doc = json.loads(path.read_text())
            doc['max_requests'] = 9
            path.write_text(json.dumps(doc))
            return response

    rpc = ReplacePolicyRPC()
    with pytest.raises(FlowError) as error:
        run_acceptance(fixture_director(rpc), tmp_path, settings)
    assert error.value.code == 'server_policy_changed'
    assert len(rpc.calls) == 1


@pytest.fixture
def sdk_source(tmp_path):
    source = tmp_path / 'sdk'
    source.mkdir()
    (source / 'install-stamp.json').write_text(json.dumps({'commit': 'f' * 40}))
    (source / 'run_agent.py').write_text(
        "from pathlib import Path\nPath(__file__).with_name('imported').touch()\n"
    )
    return source


@pytest.mark.skipif(os.name != 'posix', reason='Hermes bridge requires POSIX')
@pytest.mark.parametrize('layout', ['unknown', 'partial-legacy', 'partial-modern-with-legacy'])
def test_invalid_sdk_layout_refused_before_cli_dispatch(tmp_path, settings, sdk_source, layout):
    if layout != 'unknown':
        tools = sdk_source / 'tools'
        tools.mkdir()
        (tools / 'delegate_tool.py').touch()
    if layout == 'partial-modern-with-legacy':
        (tools / 'delegation_output_schema.py').touch()
        modern = sdk_source / 'agent' / 'subagents'
        modern.mkdir(parents=True)
        (modern / 'spawn.py').touch()
    payload = json.dumps(dict(python=sys.executable, source=str(sdk_source), expected_commit='f' * 40,
                              model='synthetic/model', base_url=settings.omniroute.base_url,
                              api_key=settings.omniroute.api_key))
    cmd = [sys.executable, '-m', 'backend.app.taskflow.live_acceptance',
           '--spend-policy', settings.spend_policy_file]
    workspace = tmp_path / 'acceptance'
    for flags in (['--check-only'], ['--allow-inference', '--workspace', str(workspace)]):
        proc = subprocess.run(cmd + flags, input=payload, text=True, capture_output=True, timeout=10)
        assert settings.omniroute.api_key not in proc.stdout + proc.stderr
        assert proc.returncode == 1
        refusal = json.loads(proc.stdout)
        assert refusal['code'] == 'hermes_sdk_layout_unsupported'
        assert refusal['bridge_calls'] == 0 and not refusal['passed']
        assert not (sdk_source / 'imported').exists()
        if flags == ['--check-only']:
            assert not workspace.exists()
    with closing(connect(workspace / 'acceptance.sqlite3')) as conn:
        for table in ('tasks', 'spend_permissions', 'spend_approvals', 'budget_requests'):
            assert conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] == 0


@pytest.fixture
def sdk_step(repository, settings, sdk_source):
    modern = sdk_source / 'agent' / 'subagents'
    modern.mkdir(parents=True)
    (modern / 'spawn.py').touch()
    schema = modern / 'output_schema.py'
    schema.touch()
    config = HermesConfig(enabled=True, source=str(sdk_source), python=sys.executable,
                          model='synthetic/model', expected_commit='f' * 40)
    rpc = FixtureRPC()
    director = HermesDirector(config, settings.omniroute, runner=rpc)
    director.spending = RuntimeSpend(repository.conn, settings)
    check_configuration(director, settings)
    flow, run = prepare(repository, director)
    return flow, run, schema, rpc


@pytest.mark.skipif(os.name != 'posix', reason='Hermes bridge requires POSIX')
def test_sdk_layout_change_before_reservation_allows_repair_in_same_db(repository, sdk_step):
    flow, run, schema, rpc = sdk_step
    schema.unlink()
    with pytest.raises(FlowError) as exc:
        step(flow, run)
    assert exc.value.code == 'hermes_sdk_layout_unsupported' and exc.value.status_code == 503
    assert not rpc.calls and not flow.list_operations(run.run_id)
    for table in ('spend_permissions', 'budget_requests'):
        assert repository.conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] == 0
    schema.touch()
    assert len(step(flow, run).artifacts) == 1
    assert len(rpc.calls) == 1


@pytest.mark.skipif(os.name != 'posix', reason='Hermes bridge requires POSIX')
def test_sdk_layout_change_after_reservation_releases_unclaimed_only(repository, sdk_step, monkeypatch):
    flow, run, schema, rpc = sdk_step
    runtime = flow.director.spending
    prepare_spend = runtime.prepare

    def reserve_then_remove(**kwargs):
        result = prepare_spend(**kwargs)
        schema.unlink()
        return result

    monkeypatch.setattr(runtime, 'prepare', reserve_then_remove)
    assert step(flow, run).status == 'failed'
    assert not rpc.calls
    conn = repository.conn
    assert [r[0] for r in conn.execute('SELECT state FROM spend_permissions')] == ['released']
    assert [r[0] for r in conn.execute('SELECT state FROM budget_requests')] == ['released'] * 3
    assert runtime.ledger.report('runtime.global')['dispatches_claimed'] == 0


@pytest.mark.parametrize('failure', [
    UncertainOperation('timeout after send'),
    TimeoutError('missing response'),
    HermesPreflightError({'phase': 'dependencies', 'error_type': 'ModuleNotFoundError'}),
])
def test_failure_after_claim_keeps_full_reserve(tmp_path, settings, failure):
    paid_policy(settings)

    class FailingRPC(FixtureRPC):
        def __call__(self, config, payload, cancelled):
            self.calls.append(payload)
            raise failure

    rpc = FailingRPC()
    expected = FlowError if isinstance(failure, UncertainOperation) else AssertionError
    with pytest.raises(expected) as exc:
        run_acceptance(fixture_director(rpc), tmp_path, settings, approved_micro_usd=80)
    if isinstance(failure, UncertainOperation):
        assert exc.value.code == 'operation_unknown'
    assert len(rpc.calls) == 1
    with closing(connect(tmp_path / 'acceptance.sqlite3')) as conn:
        assert [r[0] for r in conn.execute('SELECT state FROM spend_permissions')] == ['unknown']
        rows = conn.execute('SELECT state, estimated_micro_usd FROM budget_requests').fetchall()
        assert [tuple(r) for r in rows] == [('unknown', 10)] * 3
        assert RuntimeSpend(conn, settings).ledger.report('runtime.global')['budget_committed_micro_usd'] == 10
