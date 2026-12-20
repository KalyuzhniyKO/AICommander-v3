"""Approved disposable Python fixtures test containment; no installed Hermes needed."""
from dataclasses import replace
import json
import os
from pathlib import Path
import sys
import time

import pytest

from backend.app.taskflow import hermes
from backend.app.taskflow.hermes_config import HermesConfig
from backend.app.taskflow.ports import UncertainOperation


pytestmark=pytest.mark.skipif(os.name!='posix',reason='Live Hermes bridge targets the configured POSIX/Zorin host')


def script(tmp_path,monkeypatch,body):
    path=tmp_path/'hermes_bridge.py';path.write_text(body)
    monkeypatch.setattr(hermes,'__file__',str(tmp_path/'hermes.py'))
    return HermesConfig(python=sys.executable,timeout_seconds=2)


def test_secret_uses_stdin_not_argv_env_or_profile_file(tmp_path,monkeypatch):
    config=script(tmp_path,monkeypatch,"""
import sys,json,os
from pathlib import Path
d=json.load(sys.stdin)
print(json.dumps({'ok':True,'secret_in_argv':d['api_key'] in repr(sys.argv),
 'secret_in_env':d['api_key'] in repr(dict(os.environ)),
 'unrelated_secret_in_env':'UNRELATED_API_KEY' in os.environ,
 'scratch_exists':Path(os.environ['HERMES_HOME']).is_dir(),
 'lazy_installs_disabled':os.environ.get('HERMES_DISABLE_LAZY_INSTALLS')=='1'}))
""")
    monkeypatch.setenv('UNRELATED_API_KEY','must-not-be-inherited')
    result=hermes.run_bridge(config,{'api_key':'synthetic-stdin-only'},lambda:False)
    assert result=={'ok':True,'secret_in_argv':False,'secret_in_env':False,'unrelated_secret_in_env':False,'scratch_exists':True,'lazy_installs_disabled':True}


@pytest.mark.parametrize('kind',['timeout','cancel','output_limit','bad_json'])
def test_incomplete_transport_results_are_uncertain_and_do_not_echo_output(tmp_path,monkeypatch,kind,capsys):
    body={'timeout':'import time;time.sleep(20)',
          'cancel':'import time;time.sleep(20)',
          'output_limit':"import sys;sys.stdout.write('synthetic-private-data'*20000);sys.stdout.flush()",
          'bad_json':"print('synthetic-private-data')"}[kind]
    config=script(tmp_path,monkeypatch,body)
    if kind=='timeout':config=replace(config,timeout_seconds=1)
    start=time.monotonic()
    cancelled=(lambda:time.monotonic()-start>.2) if kind=='cancel' else (lambda:False)
    with pytest.raises(UncertainOperation) as exc:hermes.run_bridge(config,{},cancelled)
    assert time.monotonic()-start<5
    assert 'synthetic-private-data' not in str(exc.value)
    assert capsys.readouterr().out==''


def test_known_preflight_failure_and_prelaunch_cancel_are_not_reported_as_dispatch(tmp_path,monkeypatch):
    config=script(tmp_path,monkeypatch,"print('{\"ok\":false,\"dispatched\":false}')")
    with pytest.raises(RuntimeError,match='preflight'):hermes.run_bridge(config,{},lambda:False)
    with pytest.raises(RuntimeError,match='before dispatch'):hermes.run_bridge(config,{},lambda:True)


def test_config_env_bounds_do_not_echo_invalid_values(monkeypatch):
    monkeypatch.setenv('HERMES_ENABLED','true');monkeypatch.setenv('HERMES_TIMEOUT_SECONDS','secret-invalid-timeout')
    with pytest.raises(ValueError) as exc:HermesConfig.from_env()
    assert str(exc.value)=='Invalid Hermes configuration'


_BRIDGE_CASES = [None,'post_parse','context','model','schema','repeat','spend_tokens','spend_payload',
                 'multiplier','fallback','server_tools','subprocess','exec','git_mutation',
                 'git_metadata','platform_metadata']


@pytest.mark.parametrize('layout,violation',[
    (layout, violation) for layout in ('legacy','modern') for violation in _BRIDGE_CASES
] + [('unknown',None), ('modern-incomplete',None)])
def test_bridge_checks_actual_http_payload_before_dispatch(tmp_path,violation,layout):
    """Execute the real bootstrap against an approved fake SDK and MockTransport."""
    source=tmp_path/'sdk';(source/'pm').mkdir(parents=True)
    (source/'pm'/'__init__.py').write_text('')
    modules = source / ('agent/subagents' if layout == 'modern' else 'tools')
    modules.mkdir(parents=True)
    (modules/'__init__.py').touch()
    if layout == 'modern':
        (modules.parent/'__init__.py').touch()
    if layout == 'modern-incomplete':
        partial = source/'agent/subagents'
        partial.mkdir(parents=True)
        (partial/'spawn.py').touch()
    (source/'pm'/'environments.py').write_text('def selected_venv(source):return source\ndef site_packages(root):return root\n')
    (source/'install-stamp.json').write_text(json.dumps({'commit':'f'*40}))
    (source/'run_agent.py').write_text('''
import httpx, os, subprocess, sys
from pathlib import Path
root=Path(__file__).parent
if (root/'agent'/'subagents'/'output_schema.py').is_file():
 stamp=Path(os.environ['HERMES_HOME'])/'cache'/'scratch'/'.last_prune'
 if not stamp.is_file():
  subprocess.run([sys.executable,'-c','pass'],check=True)
def reply(request):
 with Path(__file__).with_name("http-dispatches").open("a") as trace:trace.write(request.method+"\\n")
 if (root/'zero').exists():
  return httpx.Response(200,json={'provider':'NVIDIA','model':'nvidia/nemotron-3.5-super-vl:free','usage':{'prompt_tokens':3,'completion_tokens':2,'cost':0}})
 return httpx.Response(200,stream=httpx.ByteStream(b'{"usage":{"prompt_tokens":3,"completion_tokens":2,"cost":"0.000001","private":"must-not-export"}}'))
class AIAgent:
 count=0
 def __init__(self,**kwargs):
  assert all(kwargs.get(k) is True for k in ('skip_context_files','skip_memory','skip_background_review'))
  assert kwargs.get('save_trajectories') is False and kwargs.get('load_soul_identity') is False
  self.kwargs=kwargs;self.__dict__.update(kwargs);self.tools=[];self._client_kwargs={}
  AIAgent.count+=1;self.session_id='fixture-'+str(AIAgent.count)
  self.client=httpx.Client(transport=httpx.MockTransport(reply))
  # Optional SDK metadata lookup must be denied but remain catchable during init.
  try:self.client.get(self.base_url+'/unsupported-metadata')
  except Exception:pass
 def close(self):self.client.close()
''')
    output_name, spawn_name = ('output_schema.py','spawn.py') if layout == 'modern' else ('delegation_output_schema.py','delegate_tool.py')
    if layout != 'unknown':
        (modules/output_name).write_text('def append_output_contract(context,schema):return context\n')
    (modules/spawn_name).write_text('''
import json
from run_agent import AIAgent
VIOLATION = '''+repr(violation)+'''
def delegate_task(goal,context,parent_agent,background):
 if VIOLATION in ('git_mutation','git_metadata','platform_metadata'):
  import subprocess
  command={'git_mutation':['git','init','unexpected-repo'],'git_metadata':['git','rev-parse','--git-dir'],'platform_metadata':['uname','-p']}[VIOLATION]
  subprocess.run(command,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
 if VIOLATION in ('subprocess','exec'):
  import subprocess,sys,os
  command=[sys.executable,'-c',"raise SystemExit(42)"]
  if VIOLATION=='subprocess':subprocess.run(command,check=True)
  else:os.execv(sys.executable,command)
 child=AIAgent(**parent_agent.kwargs)
 body={'model':child.model,'messages':[{'role':'user','content':context}],
       'response_format':child.request_overrides['response_format'],'max_tokens':child.max_tokens}
 if VIOLATION=='context':body['messages']=[]
 if VIOLATION=='model':body['model']='synthetic/other'
 if VIOLATION=='schema':body.pop('response_format')
 if VIOLATION=='spend_tokens':body['max_tokens']*=2
 if VIOLATION=='spend_payload':body['messages'][0]['content']+='x'*20000
 if VIOLATION=='multiplier':body['n']=2
 if VIOLATION=='fallback':body['models']=['expensive/other']
 if VIOLATION=='server_tools':body['functions']=[{'name':'expensive-tool'}]
 child.client.post(child.base_url+'/chat/completions',json=body)
 if VIOLATION=='post_parse':raise ValueError('after HTTP response')
 if VIOLATION=='repeat':child.client.post(child.base_url+'/chat/completions',json=body)
 return json.dumps({'results':[{'status':'completed','summary':'{}'}]})
''')
    config=HermesConfig(python=sys.executable,timeout_seconds=10)
    payload={'source':str(source),'expected_commit':'f'*40,'base_url':'http://127.0.0.1:9/v1',
             'api_key':'synthetic-private-stdin','model':'synthetic/model','max_tokens':64,
             'budget_seconds':8,'operation_id':'fixture-operation','instruction':'synthetic',
             'context':'exact synthetic handoff','output_schema':hermes.output_schema('analyst'),
             'spend_caps':{'max_payload_bytes':16384,'max_output_tokens':64}}
    if violation=='post_parse':
        (source/'zero').touch()
        with pytest.raises(UncertainOperation) as exc:
            hermes.run_bridge(config,payload,lambda:False)
        assert exc.value.zero_receipt==dict(prompt_tokens=3,completion_tokens=2,cost=0)
        assert (source/'http-dispatches').read_text().splitlines()==['POST']
        return
    if layout in ('unknown','modern-incomplete'):
        with pytest.raises(hermes.HermesPreflightError) as exc:
            hermes.run_bridge(config,payload,lambda:False)
        assert (exc.value.phase, exc.value.error_type) == ('dependencies','ModuleNotFoundError')
        assert not (source/'http-dispatches').exists()
        return
    if violation in (None,'git_metadata','platform_metadata'):
        result=hermes.run_bridge(config,payload,lambda:False)
        assert result['usage']=={'prompt_tokens':3,'completion_tokens':2,'cost':'0.000001'}
        assert result['provenance']['inference_requests']==1
        assert result['provenance']['parent_session_id']!=result['provenance']['child_session_id']
    else:
        expected=UncertainOperation if violation=='repeat' else RuntimeError
        with pytest.raises(expected) as exc:hermes.run_bridge(config,payload,lambda:False)
        assert payload['api_key'] not in str(exc.value)
    trace=source/'http-dispatches'
    sent=trace.read_text().splitlines() if trace.exists() else []
    assert sent==(['POST'] if violation in (None,'repeat','git_metadata','platform_metadata') else [])


@pytest.mark.parametrize('error',[OSError,RuntimeError])
def test_cancellation_probe_failure_after_launch_is_uncertain(tmp_path,monkeypatch,error):
    config=script(tmp_path,monkeypatch,'import time;time.sleep(20)')
    calls=0
    def broken_probe():
        nonlocal calls
        calls+=1
        if calls>1:raise error('synthetic-private-database-error')
        return False
    with pytest.raises(UncertainOperation) as exc:
        hermes.run_bridge(config,{},broken_probe)
    assert 'synthetic-private-database-error' not in str(exc.value)


def test_stream_usage_keeps_only_confirmed_counters_and_never_exports_private_fields():
    from backend.app.taskflow.hermes_bridge import _usage
    chunks=[{'overflow':False,'data':bytearray(b'data: {"choices":[]}\n\ndata: {"usage":{"prompt_tokens":4,"completion_tokens":2,"cost":0,"private":"hidden"}}\n\ndata: [DONE]\n')}]
    assert _usage(chunks)=={'prompt_tokens':4,'completion_tokens':2,'cost':'0'}
    chunks[0]['overflow']=True
    assert _usage(chunks) is None


def test_sdk_quota_preserves_structured_retry_after_without_replay(tmp_path,monkeypatch):
    config=script(tmp_path,monkeypatch,"print('{\"ok\":false,\"dispatched\":true,\"http_status\":429,\"retry_after_seconds\":600}')")
    with pytest.raises(UncertainOperation) as error:hermes.run_bridge(config,{},lambda:False)
    assert error.value.budget_outcome.kind=='quota'
    assert error.value.budget_outcome.retry_after_seconds==600


@pytest.mark.parametrize('phase,kind,expected', [('dependencies','ModuleNotFoundError',('dependencies','ModuleNotFoundError')), ('synthetic-private','private-key',('unknown','unknown'))])
def test_preflight_diagnostics_are_allowlisted(tmp_path,monkeypatch,phase,kind,expected):
    data={'ok':False,'dispatched':False,'phase':phase,'error_type':kind,'error':'synthetic-secret'}
    config=script(tmp_path,monkeypatch,'print('+repr(json.dumps(data))+')')
    with pytest.raises(hermes.HermesPreflightError) as failure:
        hermes.run_bridge(config,{},lambda:False)
    assert (failure.value.phase,failure.value.error_type)==expected
    assert str(failure.value)=='Hermes preflight failed'


def test_metadata_allowlist_pins_binary_and_child_path(tmp_path):
    from backend.app.taskflow.hermes_bridge import _metadata_command
    trusted=tmp_path/'trusted';evil=tmp_path/'evil'
    trusted.mkdir();evil.mkdir()
    for directory in (trusted,evil):
        executable=directory/'git'
        executable.write_text('#!/bin/sh\nexit 0\n')
        executable.chmod(0o700)
    approved={'git':(trusted/'git').resolve()}
    command=['git','rev-parse','--git-dir']
    assert _metadata_command(str(trusted/'git'),command,None,None,approved)
    assert _metadata_command('git',command,None,{'PATH':str(trusted)},approved)
    assert not _metadata_command(str(evil/'git'),command,None,None,approved)
    assert not _metadata_command('git',command,None,{'PATH':str(evil)},approved)
    assert not _metadata_command('git',command,None,{b'PATH':os.fsencode(evil)},approved)
    assert _metadata_command('git',command,None,{b'PATH':os.fsencode(trusted)},approved)
    assert not _metadata_command('git',command,None,{'PATH':str(trusted),b'PATH':os.fsencode(evil)},approved)
    assert not _metadata_command('git',command,str(evil),{'PATH':'.'},approved)
    assert not _metadata_command('./git',command,str(evil),{'PATH':str(trusted)},approved)
    assert not _metadata_command(str(trusted/'git'),['git','init'],None,None,approved)
