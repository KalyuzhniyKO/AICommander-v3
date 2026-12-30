"""Owner planning controls over real runtime/SQLite and a synthetic upstream RPC."""
from dataclasses import replace
from hashlib import sha256
import json
import os
import sys
from pathlib import Path
import time

import pytest

pytestmark=pytest.mark.skipif(os.environ.get('RUN_UI_TESTS')!='1' or os.name!='posix',reason='POSIX Chromium planning fixture')


@pytest.fixture
def planner_app(tmp_path,monkeypatch):
    from backend.app import main
    from backend.app.taskflow import hermes_api
    from backend.app.taskflow.hermes import HermesDirector
    from backend.app.taskflow.hermes_config import HermesConfig
    from backend.app.providers.omniroute import OmniRouteConfig
    sdk=tmp_path/'synthetic-sdk';sdk.mkdir();(sdk/'run_agent.py').write_text('# Never executed; fixture RPC replaces upstream only.\n')
    (sdk / 'tools').mkdir()
    for name in ('delegate_tool.py', 'delegation_output_schema.py'):
        (sdk / 'tools' / name).touch()
    cfg=HermesConfig(enabled=True,python=sys.executable,source=str(sdk),model='fixture/planner',expected_commit='f'*40,timeout_seconds=2,max_output_tokens=64)
    omni=OmniRouteConfig(enabled=True,base_url='https://gateway.invalid',api_key='synthetic-planner-key',max_output_tokens=64)
    now=time.time_ns()//1000000
    policy=tmp_path/'planner-price.json'
    policy.write_text(json.dumps({'schema_version':1,'verified_at_ms':now-1000,'valid_until_ms':now+86399000,
        'routes':[{'provider':'omniroute','base_url':omni.base_url,'model_id':cfg.model,'roles':['analyst','architect','developer','reviewer'],
                   'account_sha256':sha256(omni.api_key.encode()).hexdigest(),'tariff':{'input_micro_usd_per_million':0,'output_micro_usd_per_million':0},
                   'reported_cost_unit':'usd','fixed_route_verified':True,'billing_categories_verified':True,'provider_caps_verified':True,
                   'max_output_tokens':64,'timeout_seconds':2}]}),encoding='utf-8')
    monkeypatch.setattr(main,'settings',replace(main.settings,hermes=cfg,omniroute=omni,spend_policy_file=str(policy)))
    class Calls(list):
        revision_count=0
    calls=Calls()
    def rpc(config,payload,cancelled):
        calls.append(payload['role'])
        content={'analyst':{'objective':'Synthetic planning','acceptance_criteria':['Validate a fixture quantity']},
                 'architect':{'components':['Fixture validation boundary']},'developer':{'steps':['Prepare the fixture implementation plan']},
                 'reviewer':{'verdict':'approve','findings':['Planning fixture only; no code or QA execution']}}[payload['role']]
        if payload['role']=='reviewer' and calls.count('reviewer') <= getattr(calls,'revision_count',0):
            content={'verdict':'revise','findings':['Correct the fixture calculation']}
        return {'ok':True,'summary':json.dumps(content),'usage':{'prompt_tokens':1,'completion_tokens':1,'cost':0},
            'provenance':{'origin':'hermes','operation_id':payload['operation_id'],'model_id':config.model,'provider':'custom',
                'route':'omniroute','sdk_commit':config.expected_commit,'parent_session_id':'fixture-parent','child_session_id':'fixture-child',
                'tools_count':0,'inference_requests':1,'input_sha256':sha256(payload['context'].encode()).hexdigest()}}
    monkeypatch.setattr(hermes_api,'HermesDirector',lambda config,gateway:HermesDirector(config,gateway,runner=rpc))
    return calls


@pytest.fixture
def owner_page(planner_app,browser_page):
    page,expect=browser_page
    page.locator('#taskText').fill('Synthetic owner planning task')
    page.locator('#taskForm button').click()
    page.locator('#flowMode').select_option('hermes')
    expect(page.locator('#newRun')).to_be_enabled()
    return page,expect,planner_app


def create_start(page,expect):
    page.locator('#newRun').click()
    expect(page.locator('#runTask')).to_be_enabled()
    page.locator('#runTask').click()
    expect(page.locator('#stepTask')).to_be_enabled()


def test_owner_can_plan_pause_resume_and_approve_without_terminal(owner_page,monkeypatch):
    page,expect,calls=owner_page
    page.locator('#includeArchitect').check()
    expect(page.locator('#maxSteps')).to_have_value('4')
    create_start(page,expect)
    assert calls==[]
    page.locator('#pauseTask').click()
    expect(page.locator('#runTask')).to_be_enabled()
    assert calls==[]
    page.locator('#runTask').click()
    for count in range(1,5):
        page.locator('#stepTask').click()
        expect(page.locator('#artifacts > details')).to_have_count(count)
    assert calls==['analyst','architect','developer','reviewer']
    from backend.app import main
    monkeypatch.setattr(main,'settings',replace(main.settings,hermes=replace(main.settings.hermes,enabled=False)))
    page.locator('#refreshTasks').click()
    expect(page.locator('#newRun')).to_be_hidden()
    expect(page.locator('#approveTask')).to_have_text('Согласовать план')
    expect(page.locator('#approveTask')).to_be_enabled()
    expect(page.locator('#actionHint')).to_contain_text('не подтверждает код или тесты')
    page.locator('#approveTask').click()
    expect(page.locator('#taskMeta')).to_contain_text('План согласован')
    run_id=page.locator('#runSelect').input_value()
    result=page.request.get('/taskflow/v2/runs/'+run_id).json()
    assert result['status']=='done' and result['code_executed'] is False and result['qa_verified'] is False
    assert result['completion_scope']=='real_planning_artifacts_only'
    assert len(calls)==4
    assert all(a['dispatches_claimed']==4 for a in page.request.get('/spending/tasks/1').json()['accounts'])
    page.locator('#languageSelect').select_option('en')
    expect(page.locator('#approveTask')).to_have_text('Approve plan')
    if os.environ.get('OWNER_CONTROL_SCREENSHOTS'):
        folder=Path(os.environ['OWNER_CONTROL_SCREENSHOTS']);folder.mkdir(parents=True,exist_ok=True)
        page.locator('#taskDetail').screenshot(path=str(folder/'planning-owner-en.png'))


def test_owner_step_cannot_bypass_default_paid_deny(owner_page,monkeypatch):
    from backend.app import main
    page,expect,calls=owner_page
    monkeypatch.setattr(main,'settings',replace(main.settings,spend_policy_file=''))
    create_start(page,expect)
    page.locator('#stepTask').click()
    expect(page.locator('#status')).to_contain_text('Запрос модели не отправлен')
    assert calls==[]
    run_id=page.locator('#runSelect').input_value()
    assert page.request.get('/taskflow/v2/runs/'+run_id+'/operations').json()==[]
    expect(page.locator('#spendStatus')).to_contain_text('Стоимость неизвестна')
    page.locator('#stopTask').click()
    expect(page.locator('#taskMeta')).to_contain_text('Отменён')
    assert calls==[]


def test_lost_model_step_response_replays_same_command_without_new_inference(owner_page):
    page,expect,calls=owner_page
    create_start(page,expect)
    bodies=[]
    def lose(route):
        body=route.request.post_data_json
        if body.get('action')!='step':route.continue_();return
        bodies.append(body)
        if len(bodies)==1:
            assert route.fetch().ok
            route.abort()
        else:route.continue_()
    page.route('**/taskflow/v2/runs/*/commands',lose)
    page.locator('#stepTask').click()
    expect(page.locator('#retryRequest')).to_be_visible()
    assert calls==['analyst']
    page.locator('#retryRequest').click()
    expect(page.locator('#artifacts > details')).to_have_count(1)
    assert len(bodies)==2 and bodies[0]==bodies[1] and calls==['analyst']


def test_capability_failure_hides_new_model_controls_but_keeps_cancel(owner_page):
    page,expect,calls=owner_page
    create_start(page,expect)
    page.route('**/taskflow/v2/capabilities',lambda route:route.fulfill(status=503,json={'detail':'fixture unavailable'}))
    page.locator('#refreshTasks').click()
    expect(page.locator('#modeHint')).to_contain_text('не подтверждены')
    expect(page.locator('#newRun')).to_be_hidden()
    expect(page.locator('#stepTask')).to_be_hidden()
    expect(page.locator('#stopTask')).to_be_enabled()
    page.locator('#stopTask').click()
    expect(page.locator('#taskMeta')).to_contain_text('Отменён')
    assert calls==[]


def test_unknown_operation_blocks_new_model_actions_until_explicit_cancel(owner_page):
    from contextlib import closing
    from uuid import uuid4
    from backend.app import main
    from backend.app.storage.db import connect
    from backend.app.taskflow.service import Taskflow
    page,expect,calls=owner_page
    create_start(page,expect)
    run_id=int(page.locator('#runSelect').input_value())
    with closing(connect(main.settings.database_path)) as conn:
        snapshot=Taskflow(conn,mode='hermes').get(run_id)
        conn.execute("""INSERT INTO taskflow_operations(id,run_id,key_hash,request_hash,expected_version,role,goal,input_json,reason,state,worker_hash)
            VALUES(?,?,?,?,?,'analyst','fixture',?,'fixture','unknown','')""",(uuid4().hex,run_id,'fixture-key','fixture-request',snapshot.version,snapshot.model_dump_json()))
        conn.commit()
    page.locator('#refreshTasks').click()
    expect(page.locator('#operations')).to_contain_text('Исход неизвестен')
    expect(page.locator('#stepTask')).to_be_disabled()
    expect(page.locator('#runTask')).to_be_disabled()
    expect(page.locator('#newRun')).to_be_disabled()
    expect(page.locator('#stopTask')).to_be_enabled()
    page.locator('#stopTask').click()
    expect(page.locator('#taskMeta')).to_contain_text('Отменён')
    assert calls==[]


def test_inventory_controls_fail_closed(owner_page,monkeypatch):
    page,expect,calls=owner_page
    monkeypatch.delenv('PILOT_ROOT',raising=False)
    create_start(page,expect)
    for _ in range(3):
        expect(page.locator('#stepTask')).to_be_enabled()
        page.locator('#stepTask').click()
    expect(page.locator('#inventoryRefresh')).to_be_visible()
    page.locator('#inventoryRefresh').click()
    expect(page.locator('#inventoryEvidence')).to_contain_text('Пилот отключён')
    expect(page.locator('#inventoryNext')).to_be_hidden()
    assert len(calls)==3


@pytest.mark.parametrize('requested,cycles', [(1,2),(5,4)])
def test_bound_auto_review(owner_page, monkeypatch, requested, cycles):
    from backend.app.taskflow import revisions
    page,expect,calls=owner_page
    calls.revision_count=requested
    monkeypatch.setattr(revisions.profile,'PUBLIC','fixture/planner')
    monkeypatch.setattr(revisions,'quota',lambda *_:None)
    page.locator('#newRun').click()
    expect(page.locator('#autoPlan')).to_be_enabled()
    page.locator('#autoRevision').check()
    page.locator('#autoPlan').click()
    expect(page.locator('#approveTask')).to_be_enabled(timeout=20000)
    assert calls==['analyst','developer','reviewer']*cycles
    rid=page.locator('#runSelect').input_value()
    snap=page.request.get('/taskflow/v2/runs/'+rid).json()
    assert snap['owner_decision']=='pending' and snap['status']=='awaiting_owner'
    assert snap['artifacts'][-1]['content']['verdict']==('approve' if requested==1 else 'revise')
    expect(page.locator('#runSelect option')).to_have_count(cycles)


def test_resume_revision_with_manual_step(owner_page,monkeypatch):
    from backend.app.taskflow import revisions, hermes_api
    page,expect,calls=owner_page
    calls.revision_count=1
    monkeypatch.setattr(revisions.profile,'PUBLIC','fixture/planner')
    monkeypatch.setattr(revisions,'quota',lambda *_:None)
    page.locator('#newRun').click()
    expect(page.locator('#autoPlan')).to_be_enabled()
    page.locator('#autoPlan').click()
    expect(page.locator('#approveTask')).to_be_enabled()
    path='/taskflow/v2/runs/'
    parent=path+page.locator('#runSelect').input_value()
    version=page.request.get(parent).json()['version']
    headers={'X-AICommander-Request':'1'}
    response=page.request.post(parent+'/revise',headers=headers,data={'expected_version':version})
    assert response.status==200
    current=response.json()
    child=path+str(current['run_id'])
    original=hermes_api.FreePlanningSpend.route
    used=[]
    def checked(self,*args,**kwargs):
        used.append(True)
        return original(self,*args,**kwargs)
    monkeypatch.setattr(hermes_api.FreePlanningSpend,'route',checked)
    for action in ('start','step'):
        response=page.request.post(child+'/commands',headers=headers,data={
            'action':action,'idempotency_key':'manual-'+action,'expected_version':current['version']})
        assert response.status==200,response.text()
        current=response.json()
    assert used and current['steps_done']==1 and current['artifacts'][0]['role']=='analyst'
    assert calls==['analyst','developer','reviewer','analyst']


def test_manual_step_outlives_regular_panel_timeout(owner_page):
    page,expect,calls=owner_page
    create_start(page,expect)
    # The browser waits while the server has already committed exactly one result.
    def delayed(route):
        response=route.fetch()
        assert response.ok
        time.sleep(16)
        route.fulfill(response=response)
    page.route('**/taskflow/v2/runs/*/commands',delayed)
    page.locator('#stepTask').click()
    expect(page.locator('#artifacts > details')).to_have_count(1,timeout=25000)
    expect(page.locator('#retryRequest')).to_be_hidden()
    assert calls==['analyst']


def test_owner_rejection_reason_starts_new_free_cycle(owner_page, monkeypatch):
    from backend.app.taskflow import revisions
    page, expect, calls = owner_page
    monkeypatch.setattr(revisions.profile, 'PUBLIC', 'fixture/planner')
    monkeypatch.setattr(revisions, 'quota', lambda *_: None)
    page.locator('#newRun').click()
    expect(page.locator('#autoPlan')).to_be_enabled()
    page.locator('#autoPlan').click()
    expect(page.locator('#approveTask')).to_be_enabled(timeout=20000)
    original = page.locator('#runSelect').input_value()
    expect(page.locator('#ownerRejectReason')).to_be_visible()
    expect(page.locator('#rejectTask')).to_be_disabled()
    reason = 'Нужны другие критерии для второго склада'
    page.locator('#ownerRejectReason').fill(reason)
    expect(page.locator('#rejectTask')).to_be_enabled()
    page.locator('#languageSelect').select_option('en')
    expect(page.locator('#ownerRejectReason')).to_have_value(reason)
    expect(page.locator('#rejectTask')).to_have_text('Reject and revise')
    page.locator('#rejectTask').click()
    expect(page.locator('#runSelect option')).to_have_count(2, timeout=20000)
    expect(page.locator('#approveTask')).to_be_enabled(timeout=20000)
    child = page.locator('#runSelect').input_value()
    assert child != original and calls == ['analyst','developer','reviewer']*2
    parent = page.request.get('/taskflow/v2/runs/'+original).json()
    assert parent['owner_decision'] == 'rejected' and parent['reason'] == reason
    expect(page.locator('#ownerRejectReason')).to_have_value('')
    page.locator('#runSelect').select_option(original)
    expect(page.locator('#runTask')).to_be_disabled()
    expect(page.locator('#flowReason')).to_have_text(reason)
    page.set_viewport_size({'width':390,'height':844})
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')


def test_lost_owner_reject_response_resumes_free_cycle(owner_page, monkeypatch):
    from backend.app.taskflow import revisions
    page, expect, calls = owner_page
    monkeypatch.setattr(revisions.profile, 'PUBLIC', 'fixture/planner')
    monkeypatch.setattr(revisions, 'quota', lambda *_: None)
    page.locator('#newRun').click()
    expect(page.locator('#autoPlan')).to_be_enabled()
    page.locator('#autoPlan').click()
    expect(page.locator('#approveTask')).to_be_enabled(timeout=20000)
    original = page.locator('#runSelect').input_value()
    bodies = []
    def lose(route):
        bodies.append(route.request.post_data_json)
        if len(bodies) == 1:
            assert route.fetch().ok
            route.abort()
        else:
            route.continue_()
    page.route('**/taskflow/v2/runs/*/owner-decision', lose)
    page.locator('#ownerRejectReason').fill('Исправить критерии склада')
    page.locator('#rejectTask').click()
    expect(page.locator('#retryRequest')).to_be_visible()
    assert calls == ['analyst','developer','reviewer']
    page.locator('#retryRequest').click()
    expect(page.locator('#runSelect option')).to_have_count(2, timeout=10000)
    expect(page.locator('#approveTask')).to_be_enabled(timeout=20000)
    assert len(bodies)==2 and bodies[0]==bodies[1]
    assert calls==['analyst','developer','reviewer']*2
    assert page.locator('#runSelect').input_value()!=original


def test_revision_feedback_visible_after_pause_and_resume(owner_page, monkeypatch):
    from backend.app.taskflow import revisions
    page, expect, calls = owner_page
    monkeypatch.setattr(revisions.profile,'PUBLIC','fixture/planner')
    monkeypatch.setattr(revisions,'quota',lambda *_:None)
    page.locator('#newRun').click()
    expect(page.locator('#autoPlan')).to_be_enabled()
    page.locator('#autoPlan').click()
    expect(page.locator('#approveTask')).to_be_enabled()
    root='/taskflow/v2/runs/'
    parent=root+page.locator('#runSelect').input_value()
    version=page.request.get(parent).json()['version']
    headers={'X-AICommander-Request':'1'}
    reason='Исправить критерии склада'
    assert page.request.post(parent+'/owner-decision',headers=headers,data={
        'decision':'reject','expected_version':version,'reason':reason,'idempotency_key':'reject-fixture'}).ok
    version=page.request.get(parent).json()['version']
    response=page.request.post(parent+'/revise',headers=headers,data={'expected_version':version})
    assert response.ok,response.text()
    child=response.json()
    page.locator('#refreshTasks').click()
    expect(page.locator('#runSelect option')).to_have_count(2)
    page.locator('#runSelect').select_option(str(child['run_id']))
    expect(page.locator('#runTask')).to_be_enabled()
    page.locator('#runTask').click()
    expect(page.locator('#pauseTask')).to_be_enabled()
    page.locator('#commentText').fill('Пауза для проверки')
    page.locator('#pauseTask').click()
    expect(page.locator('#flowReason')).to_contain_text('Пауза для проверки')
    expect(page.locator('#flowReason')).to_contain_text(reason)
    page.locator('#runTask').click()
    expect(page.locator('#pauseTask')).to_be_enabled()
    expect(page.locator('#flowReason')).to_contain_text(reason)
    assert calls==['analyst','developer','reviewer']


def test_replayed_reject_does_not_start_second_revision(owner_page, monkeypatch):
    from backend.app.taskflow import revisions
    page, expect, calls = owner_page
    monkeypatch.setattr(revisions.profile, 'PUBLIC', 'fixture/planner')
    monkeypatch.setattr(revisions, 'quota', lambda *_: None)
    page.locator('#newRun').click()
    expect(page.locator('#autoPlan')).to_be_enabled()
    page.locator('#autoPlan').click()
    expect(page.locator('#approveTask')).to_be_enabled(timeout=20000)
    rid = page.locator('#runSelect').input_value()
    root = '/taskflow/v2/runs/' + rid
    bodies = []
    def lose(route):
        bodies.append(route.request.post_data_json)
        if len(bodies) == 1:
            assert route.fetch().ok
            route.abort()
        else:
            route.continue_()
    page.route('**/taskflow/v2/runs/*/owner-decision', lose)
    page.locator('#ownerRejectReason').fill('Другие критерии')
    page.locator('#rejectTask').click()
    expect(page.locator('#retryRequest')).to_be_visible()
    # Another client creates the child while the original browser waits for retry.
    version = page.request.get(root).json()['version']
    child = page.request.post(root+'/revise',headers={'X-AICommander-Request':'1'},data={'expected_version':version})
    assert child.ok,child.text()
    page.locator('#retryRequest').click()
    expect(page.locator('#retryRequest')).to_be_hidden()
    expect(page.locator('#runSelect option')).to_have_count(2)
    expect(page.locator('#status')).to_have_text('Все изменения сохранены')
    assert len(bodies)==2 and bodies[0]==bodies[1]
    assert calls==['analyst','developer','reviewer']
    assert page.request.get('/taskflow/v2/runs/'+str(child.json()['run_id'])).json()['status']=='planned'


def prepare_owner_reject(owner_page, monkeypatch):
    from backend.app.taskflow import revisions
    page, expect, calls = owner_page
    monkeypatch.setattr(revisions.profile, 'PUBLIC', 'fixture/planner')
    monkeypatch.setattr(revisions, 'quota', lambda *_: None)
    page.locator('#newRun').click()
    expect(page.locator('#autoPlan')).to_be_enabled()
    page.locator('#autoPlan').click()
    expect(page.locator('#approveTask')).to_be_enabled(timeout=20000)
    return page, expect, calls, page.locator('#runSelect').input_value()


@pytest.mark.parametrize('fail_path', ['/tasks', '/tasks/1', '/taskflow/v2/tasks/1/runs',
                                      '/taskflow/v2/capabilities', '/taskflow/v2/runs/*/operations'])
def test_confirmed_reject_then_failed_sync_retries_only_read(owner_page, monkeypatch, fail_path):
    page, expect, calls, parent = prepare_owner_reject(owner_page, monkeypatch)
    count = {'post':0, 'failed_get':0}
    def record(route):
        count['post']+=1
        route.continue_()
    def lose_get(route):
        if count['post'] and route.request.method=='GET' and not count['failed_get']:
            count['failed_get']+=1
            route.abort()
        else:
            route.continue_()
    page.route('**/taskflow/v2/runs/*/owner-decision',record)
    page.route('**'+fail_path,lose_get)
    page.locator('#ownerRejectReason').fill('Критерии после синхронизации')
    page.locator('#rejectTask').click()
    expect(page.locator('#retryRequest')).to_be_visible(timeout=5000)
    expect(page.locator('#status')).to_contain_text('сохранён')
    expect(page.locator('#retryRequest')).to_have_text('Повторить синхронизацию')
    assert count=={'post':1,'failed_get':1}
    assert calls==['analyst','developer','reviewer']
    page.locator('#retryRequest').click()
    expect(page.locator('#runSelect option')).to_have_count(2,timeout=20000)
    expect(page.locator('#approveTask')).to_be_enabled(timeout=20000)
    assert count=={'post':1,'failed_get':1}
    assert calls==['analyst','developer','reviewer']*2
    assert page.locator('#runSelect').input_value()!=parent


def test_confirmed_reject_then_reload_shows_stored_feedback_without_autorun(owner_page, monkeypatch):
    page, expect, calls, parent = prepare_owner_reject(owner_page, monkeypatch)
    reason='Причина после перезагрузки'
    posts=[]
    def record(route):
        posts.append(route.request.post_data_json)
        route.continue_()
    def fail_get(route):
        if posts and route.request.method=='GET':route.abort()
        else:route.continue_()
    page.route('**/taskflow/v2/runs/*/owner-decision',record)
    page.route('**/tasks',fail_get)
    page.locator('#ownerRejectReason').fill(reason)
    page.locator('#rejectTask').click()
    expect(page.locator('#status')).to_have_class('status error', timeout=5000)
    page.unroute('**/tasks')
    page.reload()
    expect(page.locator('#status')).to_have_text('Подключено')
    page.locator('#flowMode').select_option('hermes')
    page.locator('[data-task]').click()
    expect(page.locator('#taskMeta')).to_contain_text('Заблокирован')
    expect(page.locator('#flowReason')).to_have_text(reason)
    expect(page.locator('#autoPlan')).to_be_enabled()
    assert len(posts)==1 and calls==['analyst','developer','reviewer']
    page.locator('#autoPlan').click()
    expect(page.locator('#approveTask')).to_be_enabled(timeout=20000)
    assert len(posts)==1 and calls==['analyst','developer','reviewer']*2


def test_simultaneous_revision_creation_and_start_is_single_cycle(owner_page, monkeypatch):
    from backend.app.taskflow import revisions
    from threading import Barrier
    page, expect, calls, parent = prepare_owner_reject(owner_page, monkeypatch)
    root='/taskflow/v2/runs/'+parent
    version=page.request.get(root).json()['version']
    headers={'X-AICommander-Request':'1'}
    assert page.request.post(root+'/owner-decision',headers=headers,data={
        'decision':'reject','reason':'Не подходит','expected_version':version,'idempotency_key':'race-reject'}).ok
    version=page.request.get(root).json()['version']
    gate=Barrier(2,timeout=5)
    monkeypatch.setattr(revisions,'quota',lambda *_:gate.wait())
    results=page.evaluate("""async ({root,version}) => Promise.all([0,1].map(async () => {
      const r=await fetch(root+'/revise',{method:'POST',headers:{'Content-Type':'application/json','X-AICommander-Request':'1'},body:JSON.stringify({expected_version:version})});
      return [r.status,await r.json()]
    }))""",{'root':root,'version':version})
    successful=[body for status,body in results if status==200]
    assert successful,results
    assert len({body['run_id'] for body in successful})==1,results
    child=successful[0]
    runs=page.request.get('/taskflow/v2/tasks/1/runs').json()
    assert len(runs)==2 and runs[0]['run_id']==child['run_id']
    monkeypatch.setattr(revisions,'quota',lambda *_:None)
    start=page.evaluate("""async child => Promise.all([0,1].map(async n => {
        const r=await fetch('/taskflow/v2/runs/'+child.run_id+'/auto-command',{method:'POST',headers:{'Content-Type':'application/json','X-AICommander-Request':'1'},body:JSON.stringify({action:'start',expected_version:child.version,idempotency_key:'race-start-'+n})});
        return [r.status,await r.json()]
    }))""",child)
    assert sum(status==200 for status,_ in start)==1,start
    current=page.request.get('/taskflow/v2/runs/'+str(child['run_id'])).json()
    assert current['version']==child['version']+1 and current['status']=='running' and current['steps_done']==0
    assert calls==['analyst','developer','reviewer']
    step=page.evaluate("""async child => Promise.all([0,1].map(async n => {
        const r=await fetch('/taskflow/v2/runs/'+child.run_id+'/auto-command',{method:'POST',headers:{'Content-Type':'application/json','X-AICommander-Request':'1'},body:JSON.stringify({action:'step',expected_version:child.version,idempotency_key:'race-step-'+n})});
        return [r.status,await r.json()]
    }))""",current)
    assert sum(status==200 for status,_ in step)==1,step
    current=page.request.get('/taskflow/v2/runs/'+str(child['run_id'])).json()
    assert current['steps_done']==1 and calls==['analyst','developer','reviewer','analyst']


def test_confirmed_reject_sync_retry_does_not_restart_external_child(owner_page, monkeypatch):
    page, expect, calls, parent=prepare_owner_reject(owner_page, monkeypatch)
    posts=[]
    def record(route):
        posts.append(route.request.post_data_json)
        route.continue_()
    def fail_get(route):
        if posts and route.request.method=='GET':route.abort()
        else:route.continue_()
    page.route('**/taskflow/v2/runs/*/owner-decision',record)
    page.route('**/tasks',fail_get)
    page.locator('#ownerRejectReason').fill('Гонка при синхронизации')
    page.locator('#rejectTask').click()
    expect(page.locator('#retryRequest')).to_have_text('Повторить синхронизацию')
    root='/taskflow/v2/runs/'+parent
    version=page.request.get(root).json()['version']
    child=page.request.post(root+'/revise',headers={'X-AICommander-Request':'1'},data={'expected_version':version})
    assert child.ok,child.text()
    page.unroute('**/tasks')
    page.locator('#retryRequest').click()
    expect(page.locator('#retryRequest')).to_be_hidden()
    expect(page.locator('#runSelect option')).to_have_count(2)
    assert len(posts)==1 and calls==['analyst','developer','reviewer']
    assert page.request.get('/taskflow/v2/runs/'+str(child.json()['run_id'])).json()['status']=='planned'
    expect(page.locator('#runSelect')).to_have_value(str(child.json()['run_id']))
    expect(page.locator('#taskMeta')).to_contain_text('Запланирован')


def test_confirmed_manual_step_sync_retry_does_not_send_another_step(owner_page):
    page, expect, calls=owner_page
    create_start(page,expect)
    posts=[]
    def record(route):
        if route.request.post_data_json.get('action')=='step':
            posts.append(route.request.post_data_json)
        route.continue_()
    def fail_get(route):
        if posts and route.request.method=='GET':route.abort()
        else:route.continue_()
    page.route('**/taskflow/v2/runs/*/commands',record)
    page.route('**/tasks',fail_get)
    page.locator('#stepTask').click()
    expect(page.locator('#retryRequest')).to_have_text('Повторить синхронизацию')
    assert calls==['analyst'] and len(posts)==1
    page.unroute('**/tasks')
    page.locator('#retryRequest').click()
    expect(page.locator('#artifacts > details')).to_have_count(1)
    expect(page.locator('#retryRequest')).to_be_hidden()
    assert calls==['analyst'] and len(posts)==1


@pytest.mark.parametrize('decision',['approve','reject'])
def test_superseded_reviewer_plan_rejects_owner_mutation_at_api(owner_page, monkeypatch, decision):
    from backend.app.taskflow import revisions
    page,expect,calls=owner_page
    calls.revision_count=1
    monkeypatch.setattr(revisions.profile,'PUBLIC','fixture/planner')
    monkeypatch.setattr(revisions,'quota',lambda *_:None)
    page.locator('#newRun').click()
    expect(page.locator('#autoPlan')).to_be_enabled()
    page.locator('#autoPlan').click()
    expect(page.locator('#approveTask')).to_be_enabled()
    rid=page.locator('#runSelect').input_value()
    root='/taskflow/v2/runs/'+rid
    parent=page.request.get(root).json()
    assert parent['artifacts'][-1]['content']['verdict']=='revise'
    headers={'X-AICommander-Request':'1'}
    child=page.request.post(root+'/revise',headers=headers,data={'expected_version':parent['version']})
    assert child.ok,child.text()
    result=page.request.post(root+'/owner-decision',headers=headers,data={
       'decision':decision,'expected_version':parent['version'],'idempotency_key':'stale-owner-'+decision,
       'reason':'Исторический план'})
    assert result.status==409,result.text()
    assert result.json()['detail']['code']=='superseded_plan'
    assert page.request.get(root).json()==parent
    assert page.request.get('/taskflow/v2/runs/'+str(child.json()['run_id'])).json()==child.json()
    assert calls==['analyst','developer','reviewer']


def test_history_is_visible_but_superseded_owner_controls_disabled(owner_page, monkeypatch):
    from backend.app.taskflow import revisions
    page,expect,calls=owner_page
    calls.revision_count=1
    monkeypatch.setattr(revisions.profile,'PUBLIC','fixture/planner')
    monkeypatch.setattr(revisions,'quota',lambda *_:None)
    page.locator('#newRun').click()
    expect(page.locator('#autoPlan')).to_be_enabled()
    page.locator('#autoPlan').click()
    expect(page.locator('#approveTask')).to_be_enabled()
    rid=page.locator('#runSelect').input_value()
    root='/taskflow/v2/runs/'+rid
    parent=page.request.get(root).json()
    child=page.request.post(root+'/revise',headers={'X-AICommander-Request':'1'},data={'expected_version':parent['version']})
    assert child.ok,child.text()
    page.locator('#refreshTasks').click()
    expect(page.locator('#runSelect option')).to_have_count(2)
    page.locator('#runSelect').select_option(rid)
    expect(page.locator('#runSelect')).to_be_enabled()
    expect(page.locator('#artifacts > details')).to_have_count(3)
    expect(page.locator('#approveTask')).to_be_disabled()
    expect(page.locator('#rejectTask')).to_be_disabled()
    expect(page.locator('#autoPlan')).to_be_disabled()
    assert page.request.get(root).json()==parent
    page.locator('#runSelect').select_option(str(child.json()['run_id']))
    expect(page.locator('#autoPlan')).to_be_enabled()
    assert calls==['analyst','developer','reviewer']


def test_approved_owner_decision_replays_without_mutating_history(owner_page, monkeypatch):
    page,expect,calls,rid=prepare_owner_reject(owner_page,monkeypatch)
    root='/taskflow/v2/runs/'+rid
    parent=page.request.get(root).json()
    headers={'X-AICommander-Request':'1'}
    body={'decision':'approve','reason':'Версия принята','expected_version':parent['version'],'idempotency_key':'approved-original'}
    accepted=page.request.post(root+'/owner-decision',headers=headers,data=body)
    assert accepted.ok
    assert accepted.json()['owner_decision']=='approved'
    next_run=page.request.post('/taskflow/v2/tasks/1/runs',headers=headers,data={
        'idempotency_key':'another-run','max_steps':3})
    assert next_run.ok,next_run.text()
    replay=page.request.post(root+'/owner-decision',headers=headers,data=body)
    assert replay.ok and replay.json()==accepted.json()
    assert page.request.get(root).json()==accepted.json()
    assert page.request.get('/taskflow/v2/runs/'+str(next_run.json()['run_id'])).json()==next_run.json()
    assert calls==['analyst','developer','reviewer']


def test_stale_tab_owner_approve_conflict_returns_to_latest(owner_page,monkeypatch):
    from backend.app.taskflow import revisions
    page,expect,calls=owner_page
    calls.revision_count=1
    monkeypatch.setattr(revisions.profile,'PUBLIC','fixture/planner')
    monkeypatch.setattr(revisions,'quota',lambda *_:None)
    page.locator('#newRun').click()
    expect(page.locator('#autoPlan')).to_be_enabled()
    page.locator('#autoPlan').click()
    expect(page.locator('#approveTask')).to_be_enabled()
    rid=page.locator('#runSelect').input_value()
    root='/taskflow/v2/runs/'+rid
    parent=page.request.get(root).json()
    child=page.request.post(root+'/revise',headers={'X-AICommander-Request':'1'},data={'expected_version':parent['version']})
    assert child.ok,child.text()
    # Still stale on screen: another client created the child, not this tab.
    expect(page.locator('#approveTask')).to_be_enabled()
    page.locator('#approveTask').click()
    expect(page.locator('#status')).to_contain_text('Есть более новая версия')
    expect(page.locator('#runSelect')).to_have_value(str(child.json()['run_id']))
    expect(page.locator('#retryRequest')).to_be_hidden()
    expect(page.locator('#approveTask')).to_be_disabled()
    assert page.request.get(root).json()==parent
    assert calls==['analyst','developer','reviewer']
    # Explicitly complete the current child on the same fixture, then approve it.
    page.locator('#autoPlan').click()
    expect(page.locator('#approveTask')).to_be_enabled(timeout=20000)
    page.locator('#approveTask').click()
    expect(page.locator('#taskMeta')).to_contain_text('План согласован')
    result=page.request.get('/taskflow/v2/runs/'+str(child.json()['run_id'])).json()
    assert result['owner_decision']=='approved' and not result['code_executed'] and not result['qa_verified']
    assert calls==['analyst','developer','reviewer']*2
