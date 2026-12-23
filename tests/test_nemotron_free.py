"""Offline only. Fake provider metadata, disposable SQLite and no external requests."""

import json
import time
from contextlib import closing
from unittest.mock import Mock

import pytest

from backend.app.budgets.models import Outcome, Usage
from backend.app.budgets.runtime import RuntimeSpend, SpendDenied
from backend.app.config import Settings
from backend.app.nemotron import guard, profile, renew
from backend.app.nemotron.profile import BASE, DAY, MODEL, PUBLIC
from backend.app.providers.omniroute import OmniRouteConfig
from backend.app.storage.db import connect, init_db


@pytest.fixture
def account(tmp_path, monkeypatch):
    monkeypatch.setenv("AICOMMANDER_NEMOTRON_DAILY", "1")
    key = "synthetic-test-identity"
    now = [DAY * 3 - 300000]
    path = tmp_path / "policy.json"

    def publish():
        path.write_text(
            json.dumps(
                dict(
                    profile.template(key),
                    verified_at_ms=now[0] - 1000,
                    valid_until_ms=now[0] + DAY - 1000,
                )
            )
        )

    publish()
    cfg = Settings(
        spend_policy_file=str(path),
        omniroute=OmniRouteConfig(enabled=True, base_url=BASE, api_key=key),
    )
    with closing(connect(tmp_path / "qa.db")) as db:
        init_db(db)
        db.execute(
            "INSERT INTO tasks(title,description,project_id) VALUES('fixture','synthetic',1)"
        )
        db.commit()
        rt = RuntimeSpend(db, cfg, clock_ms=lambda: now[0])

        def send():
            token = "a" * 64
            oid, _ = rt.prepare(
                task_id=1,
                run_id=None,
                origin="hermes",
                role="analyst",
                provider="omniroute",
                model=PUBLIC,
                base_url=BASE,
                context_sha256=token,
            )
            rt.claim(oid, context_sha256=token, base_url=BASE)
            return oid

        yield rt, now, path, publish, send


def completed():
    return Outcome(
        kind="completed",
        http_status=200,
        usage=Usage(input_tokens=3, output_tokens=2, cost_micro_usd=0),
    )


def test_midnight_preserves_all_history_and_scopes(account):
    rt, now, path, publish, send = account
    for _ in range(50):
        rt.finish(send(), completed())
    with pytest.raises(SpendDenied, match="request_limit"):
        send()
    assert all(a["remaining_requests"] == 0 for a in rt.status(1)["accounts"])
    now[0] = 3 * DAY
    for a in rt.status(1)["accounts"]:
        assert a["quota_reset_ms"] == 4 * DAY
        assert a["remaining_requests"] == 50 and a["quota_tokens"] == 0
        assert a["tokens_committed"] == 250 and a["dispatches_claimed"] == 50
    rt.finish(send(), completed())
    assert rt.conn.execute("select count(*) from budget_requests").fetchone()[0] == 153
    assert all(a["remaining_requests"] == 49 for a in rt.status(1)["accounts"])


def test_daily_window_is_opt_in(account, monkeypatch):
    rt, now, _, _, send = account
    monkeypatch.delenv("AICOMMANDER_NEMOTRON_DAILY")
    rt.finish(send(), completed())
    now[0] += DAY // 2
    a = rt.ledger.report("runtime.global")
    assert a["remaining_requests"] == 49 and "quota_reset_ms" not in a


@pytest.mark.parametrize("state", ["unknown", "dispatched", "overrun", "reserved"])
def test_holds_survive_midnight_and_prevent_renewal(account, state):
    rt, now, path, publish, send = account
    if state == "reserved":
        rt.prepare(
            task_id=1,
            run_id=None,
            origin="hermes",
            role="analyst",
            provider="omniroute",
            model=PUBLIC,
            base_url=BASE,
            context_sha256="a" * 64,
        )
    else:
        op = send()
        if state == "unknown":
            rt.finish(op)
        if state == "overrun":
            rt.finish(
                op,
                Outcome(
                    kind="completed",
                    http_status=200,
                    usage=Usage(input_tokens=1, output_tokens=1, cost_micro_usd=1),
                ),
            )
    now[0] += DAY + 1
    publish()
    with pytest.raises(ValueError):
        renew.renew_accounts(rt.conn, path, rt.clock)
    assert not rt.conn.execute("select 1 from spend_approvals").fetchone()
    a = rt.ledger.report("runtime.global")
    if state == "overrun":
        assert a["overrun"] and a["budget_committed_micro_usd"] == 1
    else:
        assert a["states"] == {state: 1} and a["remaining_requests"] == 49


def test_time_only_renewal_once_per_expired_scope(account):
    rt, now, path, publish, send = account
    rt.finish(send(), completed())
    now[0] += DAY + 1
    publish()
    with pytest.raises(SpendDenied, match="deadline_exhausted"):
        send()
    assert renew.renew_accounts(rt.conn, path, rt.clock) == 3
    assert renew.renew_accounts(rt.conn, path, rt.clock) == 0
    rt.finish(send(), completed())
    s = rt.status(1)
    assert len(s["approvals"]) == 3
    assert all(
        a["requests_committed"] == 2
        and a["remaining_requests"] == 49
        and not a["limits"]["allow_paid"]
        for a in s["accounts"]
    )


@pytest.fixture
def metadata(monkeypatch):
    monkeypatch.setattr(guard, "private", lambda p: "synthetic-test")
    price = {"prompt": "0", "completion": "0"}
    k = dict(
        limit=0,
        include_byok_in_limit=True,
        is_free_tier=True,
        usage=0,
        byok_usage=0,
        expires_at="2099-01-01T00:00:00Z",
        free_model_daily_requests=dict(limit=50, used=49, remaining=1),
    )
    endpoint = dict(
        tag="nvidia",
        model_id=MODEL,
        status=0,
        pricing=price,
        supported_parameters=["structured_outputs", "response_format", "max_tokens"],
        max_prompt_tokens=65536,
        max_completion_tokens=2048,
    )
    m = {
        "key": k,
        "models/user": [dict(id=MODEL, pricing=price)],
        "models/" + MODEL + "/endpoints": {"endpoints": [endpoint]},
    }
    monkeypatch.setattr(guard, "get", lambda path, *args, **kw: m[path])
    return k, price, endpoint


@pytest.mark.parametrize(
    "case", ["quota", "missing", "negative", "vendor", "cost", "byok", "expired", "schema", "paid"]
)
def test_uncertain_or_paid_metadata_never_posts(tmp_path, monkeypatch, metadata, case):
    k, price, ep = metadata
    guard.verify()
    if case == "quota":
        k["free_model_daily_requests"].update(used=50, remaining=0)
    if case == "negative":
        k["free_model_daily_requests"].update(used=-1, remaining=51)
    if case == "missing":
        del k["free_model_daily_requests"]
    if case == "vendor":
        ep["tag"] = "other"
    if case == "cost":
        price["request"] = "0.01"
    if case == "byok":
        k["include_byok_in_limit"] = False
    if case == "expired":
        k["expires_at"] = "2000-01-01T00:00:00Z"
    if case == "schema":
        ep["supported_parameters"] = []
    if case == "paid":
        k["limit"] = 1
    monkeypatch.setattr(guard, "D", tmp_path)
    (tmp_path / "enabled").touch()
    (tmp_path / "events.jsonl").touch()
    monkeypatch.setattr(guard, "policy_gate", lambda: None)
    post = Mock()
    monkeypatch.setattr(guard, "request", post)
    with pytest.raises(ValueError):
        guard.dispatch(body())
    post.assert_not_called()


def body():
    return dict(model=MODEL, messages=[{"role": "user", "content": "fixture"}], max_tokens=2048)


def test_dispatch_caps_and_no_alternate():
    data = json.loads(guard.prepare(body()))
    assert data["max_tokens"] == 768
    assert data["provider"] == dict(
        only=["nvidia"],
        allow_fallbacks=False,
        require_parameters=True,
        max_price=dict(prompt=0, completion=0, request=0, image=0),
    )
    for variant in [
        dict(model="auto"),
        dict(model=MODEL[:-5]),
        dict(models=["other"]),
        dict(provider={"allow_fallbacks": True}),
        dict(max_tokens=2049),
    ]:
        with pytest.raises(ValueError):
            guard.prepare({**body(), **variant})


def test_gateway_rate_limit_and_uncertain_delivery(tmp_path, monkeypatch, metadata):
    now = [86400 * 22000 + 300]
    monkeypatch.setattr(time, "time", lambda: now[0])
    monkeypatch.setattr(guard, "D", tmp_path)
    monkeypatch.setattr(guard, "policy_gate", lambda: None)
    monkeypatch.setattr(guard, "private", lambda p: "synthetic-test")
    (tmp_path / "enabled").touch()
    log = tmp_path / "events.jsonl"
    log.write_text((json.dumps(dict(event="dispatch", time=now[0] - 100)) + "\n") * 50)
    client = Mock()
    monkeypatch.setattr(guard.http.client, "HTTPSConnection", client)
    response = client.return_value.getresponse.return_value
    response.status = 429
    response.read.return_value = b""
    response.getheader.return_value = "120"
    with pytest.raises(ValueError):
        guard.dispatch(body())
    client.assert_not_called()
    now[0] += 86400
    assert guard.dispatch(body())[0] == 429
    now[0] += 61
    with pytest.raises(ValueError):
        guard.dispatch(body())
    assert client.call_count == 1
    now[0] += 60
    client.return_value.getresponse.side_effect = TimeoutError()
    with pytest.raises(TimeoutError):
        guard.dispatch(body())
    now[0] += 86400
    with pytest.raises(ValueError):
        guard.dispatch(body())
    assert client.call_count == 2 and (tmp_path / "unresolved").exists()


def test_failed_verification_withdraws_policy(tmp_path, monkeypatch):
    p = tmp_path / "active.json"
    p.write_text("{}")
    monkeypatch.setattr(renew, "POL", p)
    monkeypatch.setattr(renew, "C", tmp_path)
    monkeypatch.setattr(renew, "DB", tmp_path / "absent")
    monkeypatch.setattr(renew, "update", Mock(side_effect=TimeoutError()))
    with pytest.raises(SystemExit):
        renew.run()
    assert not p.exists() and (tmp_path / "nemotron-policy.blocked").exists()


def test_revalidation_before_post_and_actual_zero_cost(tmp_path, monkeypatch, metadata):
    monkeypatch.setattr(guard, "D", tmp_path)
    (tmp_path / "enabled").touch()
    (tmp_path / "events.jsonl").touch()
    gate = Mock(side_effect=[None, ValueError("policy withdrawn")])
    monkeypatch.setattr(guard, "policy_gate", gate)
    post = Mock(
        return_value=(
            200,
            json.dumps(
                dict(
                    model=MODEL,
                    provider="NVIDIA",
                    usage=dict(prompt_tokens=10, completion_tokens=5, cost=0),
                )
            ).encode(),
        )
    )
    monkeypatch.setattr(guard, "request", post)
    with pytest.raises(ValueError):
        guard.dispatch(body())
    post.assert_not_called()
    monkeypatch.setattr(guard, "policy_gate", lambda: None)
    assert guard.dispatch(body())[0] == 200
    assert post.call_count == 1 and not (tmp_path / "unresolved").exists()
    post.return_value = (200, b'{"usage":{"cost":1}}')
    with pytest.raises(ValueError):
        guard.dispatch(body())
    assert (tmp_path / "unresolved").exists()


@pytest.mark.skipif(__import__("os").name != "posix", reason="Linux user-service file permissions")
@pytest.mark.parametrize('bootstrap',[False, True])
def test_published_policy_rechecks_template_and_preserves_fresh_window(
    tmp_path, monkeypatch, metadata, bootstrap
):
    from backend.app.taskflow.hermes_config import HermesConfig

    key = "fixture-private-identity"
    sdk = tmp_path / "sdk"
    tools = sdk / "tools"
    tools.mkdir(parents=True)
    for f in ("delegate_tool.py", "delegation_output_schema.py"):
        (tools / f).touch()
    (sdk / "run_agent.py").touch()
    (tmp_path / "enabled").touch()
    pol = tmp_path / "policy.json"
    db = tmp_path / "test.db"
    with closing(connect(db)) as conn:
        init_db(conn)
    for module in (renew, profile):
        for name, path in [("C", tmp_path), ("D", tmp_path), ("POL", pol)]:
            monkeypatch.setattr(module, name, path)
    monkeypatch.setattr(renew, "DB", db)
    import sys

    def settings(path):
        return Settings(
            spend_policy_file=str(path),
            omniroute=OmniRouteConfig(enabled=True, base_url=BASE, api_key=key),
            hermes=HermesConfig(
                enabled=True,
                python=sys.executable,
                source=str(sdk),
                expected_commit="f" * 40,
                model=PUBLIC,
            ),
        )

    monkeypatch.setattr(renew, "settings", settings)
    for name, v in [
        ("hermes.key", key),
        ("nemotron-free-template.json", json.dumps(profile.template(key))),
    ]:
        f = tmp_path / name
        f.write_text(v)
        f.chmod(0o600)
    monkeypatch.delenv("AICOMMANDER_NEMOTRON_AUTO_PROBE",raising=False)
    if bootstrap:
        monkeypatch.setattr(guard,'D',tmp_path)
        metadata[0]['free_model_daily_requests'].update(used=0,remaining=50)
        metadata[2].update(status=-2,uptime_last_5m=100,uptime_last_30m=95)
        (tmp_path/'events.jsonl').touch()
        def send(*args,**kwargs):
            # Never publish the temporary policy or hold a writer lock over inference.
            assert not pol.exists()
            with closing(connect(db)) as other:
                other.execute('BEGIN IMMEDIATE')
                other.rollback()
            return 200,json.dumps(dict(model=MODEL,provider='Nvidia',
                choices=[dict(message=dict(content='OK'),finish_reason='stop')],
                usage=dict(prompt_tokens=4,completion_tokens=1,cost=0))).encode()
        post=Mock(side_effect=send)
        monkeypatch.setattr(guard,'request',post)
        with pytest.raises(SystemExit):
            renew.run()
        post.assert_not_called()
        monkeypatch.setenv("AICOMMANDER_NEMOTRON_AUTO_PROBE","1")
        renew.run()
        profile.policy_gate()
        renew.run()
        assert post.call_count==1
        with closing(connect(db)) as other:
            assert other.execute("select count(*) from spend_permissions").fetchone()[0]==0
        return
    renew.run()
    profile.policy_gate()
    old = pol.read_bytes()
    renew.run()
    assert pol.read_bytes() == old
    metadata[0]["free_model_daily_requests"].update(remaining=0, used=50)
    with pytest.raises(SystemExit):
        renew.run()
    assert not pol.exists()
    metadata[0]["free_model_daily_requests"].update(remaining=50, used=0)
    renew.run()
    profile.policy_gate()

    # Simulate a second connection reserving after the first check but before publication.
    old = pol.read_bytes()

    def start_operation():
        with closing(connect(db)) as concurrent:
            concurrent.execute(
                "INSERT INTO tasks(title,description,project_id) VALUES('QA','test',1)"
            )
            concurrent.commit()
            runtime = RuntimeSpend(concurrent, settings(pol))
            runtime.prepare(
                task_id=1,
                run_id=None,
                origin="hermes",
                role="analyst",
                provider="omniroute",
                model=PUBLIC,
                base_url=BASE,
                context_sha256="b" * 64,
            )
        (tmp_path / "unresolved").touch()

    monkeypatch.setattr(guard, "verify", start_operation)
    renew.run()
    assert pol.read_bytes() == old
    with closing(connect(db)) as conn:
        assert conn.execute("SELECT state FROM spend_permissions").fetchone()[0] == "reserved"
        assert conn.execute("SELECT count(*) FROM spend_approvals").fetchone()[0] == 0


def test_slow_metadata_cannot_start_late_inference(tmp_path, monkeypatch, metadata):
    monkeypatch.setattr(guard, "D", tmp_path)
    monkeypatch.setattr(guard, "policy_gate", lambda: None)
    (tmp_path / "enabled").touch()
    (tmp_path / "events.jsonl").touch()
    now = [100]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    fake_get = guard.get

    def slow(*args, deadline):
        assert deadline == 120
        now[0] += 8
        return fake_get(*args)

    monkeypatch.setattr(guard, "get", slow)
    post = Mock()
    monkeypatch.setattr(guard, "request", post)
    with pytest.raises(TimeoutError):
        guard.dispatch(body(), deadline=120)
    post.assert_not_called()
    assert not (tmp_path / "unresolved").exists()


def test_upstream_uses_remaining_budget(monkeypatch):
    client = Mock()
    monkeypatch.setattr(guard.http.client, "HTTPSConnection", client)
    now = [124]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])

    def slow_read(size):
        now[0] = 161
        return b"{}"

    client.return_value.getresponse.return_value.read.side_effect = slow_read
    with pytest.raises(TimeoutError):
        guard.request("chat/completions", b"{}", deadline=160)
    client.assert_called_once_with("openrouter.ai", timeout=36)
    assert client.return_value.request.call_count == 1

def test_precise_minus_two_gate(metadata,monkeypatch,tmp_path):
    k,price,ep=metadata
    import time
    monkeypatch.setattr(guard,"D",tmp_path)
    ep.update(status=-2,uptime_last_5m=80,uptime_last_30m=90)
    with pytest.raises(ValueError):guard.verify()
    def receipt(age=0,**kw):
        now=int(time.time())-age
        rows=[dict(time=now-1,event="dispatch",output_limit=100),dict(time=now,event="response",status=200,input_tokens=2,output_tokens=1,verified=True,zero=True,nvidia=True,model_ok=True)]
        rows[1].update(kw)
        (tmp_path/"events.jsonl").write_text("\n".join(map(json.dumps,rows)))
    for changes in (dict(age=43201),dict(age=-60),dict(zero=False),dict(verified=False),dict(nvidia=False),dict(model_ok=False)):
        receipt(**changes)
        with pytest.raises(ValueError):guard.verify()
    receipt()
    guard.verify()
    for code in [-1,-3,-5,-10,False]:
        ep["status"]=code
        with pytest.raises(ValueError):guard.verify()
    ep["status"]=-2
    price["request"]="0.01"
    with pytest.raises(ValueError):guard.verify()

def test_role_budget():
    from backend.app.taskflow.hermes import output_schema
    for role in ('analyst','architect','developer','reviewer'):
        req=body()
        req['response_format']=dict(type='json_schema',json_schema=dict(name='role_artifact',strict=True,schema=output_schema(role)))
        prepared=json.loads(guard.prepare(req))
        assert prepared['max_tokens']==2048 and prepared['reasoning']=={'enabled':False}
        assert prepared['provider']['allow_fallbacks'] is False
        assert prepared['provider']['only']==['nvidia']
        assert not any(prepared['provider']['max_price'].values())


def test_batch_requires_three_remaining(metadata):
    key,_,_=metadata
    with pytest.raises(ValueError):
        guard.verify(minimum_requests=3)
    key['free_model_daily_requests'].update(used=47,remaining=3)
    guard.verify(minimum_requests=3)


@pytest.fixture
def probe(tmp_path,metadata,monkeypatch):
    key,price,ep=metadata
    key['free_model_daily_requests'].update(used=0, remaining=50)
    ep.update(status=-2,uptime_last_5m=90,uptime_last_30m=95)
    monkeypatch.setenv('AICOMMANDER_NEMOTRON_AUTO_PROBE','1')
    monkeypatch.setattr(guard,'D',tmp_path)
    (tmp_path/'enabled').touch()
    (tmp_path/'events.jsonl').touch()
    monkeypatch.setattr(guard,'policy_gate',lambda *a:None)
    post=Mock(return_value=(200,json.dumps(dict(model=MODEL,provider='Nvidia',
        choices=[dict(message=dict(content='OK'),finish_reason='stop')],
        usage=dict(prompt_tokens=5,completion_tokens=1,cost=0))).encode()))
    monkeypatch.setattr(guard,'request',post)
    now=[86400*20000+50000]
    monkeypatch.setattr(time,'time',lambda:now[0])
    return now,post


def test_probe_preserves_dispatch_gate_and_renews_only_when_due(probe,metadata,tmp_path):
    now,post=probe
    before=Mock()
    candidate=tmp_path/'candidate'
    with pytest.raises(ValueError):
        guard.dispatch({**body(),'probe':True})
    post.assert_not_called()
    assert guard.refresh_evidence(candidate,before)
    before.assert_called_once_with()
    assert post.call_args.args[0]=='chat/completions'
    payload=json.loads(post.call_args.args[1])
    assert payload['messages']==[{'role':'user','content':'Reply with OK only.'}]
    assert payload['max_tokens']==128 and payload['model']==MODEL
    assert payload['provider']['only']==['nvidia']
    assert payload['provider']['allow_fallbacks'] is False
    assert not any(payload['provider']['max_price'].values())
    assert guard.recent_free_success()
    now[0]+=11*3600-1
    assert not guard.refresh_evidence(candidate,before)
    now[0]+=1
    assert guard.refresh_evidence(candidate,before)
    assert post.call_count==2
    now[0]+=13*3600
    assert not guard.recent_free_success()
    assert guard.refresh_evidence(candidate,before)
    assert post.call_count==3
    metadata[2]['status']=0
    now[0]+=86400
    assert not guard.refresh_evidence(candidate,before)
    assert post.call_count==3


@pytest.mark.parametrize('case',['off','unknown','overrun','expired','price','paid','vendor','status','uptime','missing','last','day','minute','cooldown','cap','withdrawn','unresolved','clock'])
def test_no_probe_on_unverified_state(probe,metadata,tmp_path,monkeypatch,case):
    now,post=probe
    key,price,ep=metadata
    gate=Mock()
    if case=='off':monkeypatch.delenv('AICOMMANDER_NEMOTRON_AUTO_PROBE')
    if case in ('overrun','unknown'):gate.side_effect=ValueError(case)
    if case=='expired':key['expires_at']='2001-01-01T00:00:00Z'
    if case=='price':price['request']='0.001'
    if case=='paid':key['limit']=1
    if case=='vendor':ep['tag']='other'
    if case=='status':ep['status']=-1
    if case=='uptime':ep['uptime_last_5m']=0
    if case=='last':key['free_model_daily_requests'].update(used=49,remaining=1)
    if case=='day':
        for _ in range(49):guard.event('dispatch')
        now[0]+=3601
    if case=='minute':
        for _ in range(20):guard.event('dispatch')
    if case=='cap':
        for _ in range(3):guard.event('dispatch',probe=True)
        now[0]+=3601
    if case=='cooldown':guard.event('rate_limited',retry_until=now[0]+60)
    if case=='clock':
        guard.event('dispatch')
        now[0]-=1
    if case=='missing':(tmp_path/'events.jsonl').unlink()
    if case=='withdrawn':(tmp_path/'enabled').unlink()
    if case=='unresolved':(tmp_path/'unresolved').touch()
    with pytest.raises(ValueError):
        guard.refresh_evidence(tmp_path/'candidate',gate)
    post.assert_not_called()


@pytest.mark.parametrize('case',['timeout','paid','wrong_provider','429','empty','truncated','no_choice'])
def test_probe_failure_cannot_be_replayed(probe,tmp_path,case):
    now,post=probe
    if case=='timeout':post.side_effect=TimeoutError()
    if case=='429':post.return_value=(429,b'')
    if case in ('paid','wrong_provider','empty','truncated','no_choice'):
        row=json.loads(post.return_value[1])
        if case=='paid':row['usage']['cost']=1
        if case=='wrong_provider':row['provider']='other'
        if case=='truncated':row['choices'][0]['finish_reason']='length'
        if case=='no_choice':row.pop('choices')
        if case=='empty':row['usage']['completion_tokens']=0
        post.return_value=200,json.dumps(row).encode()
    for _ in range(2):
        with pytest.raises((TimeoutError,ValueError)):
            guard.refresh_evidence(tmp_path/'candidate',lambda:None)
        now[0]+=300
    assert post.call_count==1
    assert (tmp_path/'unresolved').exists()==(case!='429')
    assert not guard.recent_free_success()
