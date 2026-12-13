"""Test routes, input/output and invocation limits with a local stub only."""
import json
from pathlib import Path
import sys

import pytest

from backend.app.execution import ExecutionError
from backend.app.localrun.codex_transport import _BLOCKED_ENV, request_choice


@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX fake executable')
@pytest.mark.parametrize('mode', ['ChatGPT', 'API key'])
def test_detects_login_and_never_executes_for_api_mode(tmp_path, monkeypatch, mode):
    for key in _BLOCKED_ENV:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv('PRIVATE_TEST_VARIABLE', 'do-not-forward')
    fake = tmp_path / 'codex'
    trace = tmp_path / 'trace'
    fake.write_text(
        f'#!{sys.executable}\n'
        'import os,sys\n'
        'from pathlib import Path\n'
        'assert "PRIVATE_TEST_VARIABLE" not in os.environ\n'
        'args=sys.argv[1:]\n'
        f'f=Path({str(trace)!r})\n'
        'with f.open("a") as h: h.write(("login" if args[0]=="login" else "exec")+"\\n")\n'
        'if args == ["login","status"]:\n'
        f'    print({("Logged in using " + mode)!r}, file=sys.stderr)\n'
        'else:\n'
        '    assert args[:3] == ["--ask-for-approval","never","exec"]\n'
        '    assert "--ignore-user-config" in args and "--ephemeral" in args\n'
        '    assert args[args.index("--sandbox")+1] == "read-only"\n'
        '    assert \'model_provider="openai"\' in args\n'
        '    Path(args[args.index("--output-last-message")+1]).write_text(\'{"body":"example"}\')\n',
        encoding='utf-8')
    fake.chmod(0o700)
    if mode == 'API key':
        with pytest.raises(ExecutionError, match='logged in using ChatGPT'):
            request_choice(fake, tmp_path, tmp_path, 'fixed prompt')
        assert trace.read_text().splitlines() == ['login']
    else:
        assert json.loads(request_choice(fake, tmp_path, tmp_path, 'fixed prompt')) == {'body':'example'}
        assert trace.read_text().splitlines() == ['login', 'exec']


@pytest.mark.parametrize('key', _BLOCKED_ENV)
def test_refuses_route_override_before_invocation(tmp_path, monkeypatch, key):
    monkeypatch.setenv(key, 'fixture-override')
    with pytest.raises(ExecutionError, match='API keys'):
        request_choice(tmp_path / 'never-run', tmp_path, tmp_path, 'fixed prompt')


def test_rejects_oversized_prompt_before_launch(tmp_path, monkeypatch):
    for key in _BLOCKED_ENV:
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(ExecutionError, match='prompt exceeds'):
        request_choice(tmp_path / 'never-run', tmp_path, tmp_path, 'a' * 4097)


@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX directory mode')
def test_rejects_shared_writable_scratch_and_symlinked_home(tmp_path, monkeypatch):
    for key in _BLOCKED_ENV:
        monkeypatch.delenv(key, raising=False)
    scratch = tmp_path / 'scratch'
    scratch.mkdir(mode=0o700)
    scratch.chmod(0o777)
    with pytest.raises(ExecutionError, match='controlled by the current user'):
        request_choice(tmp_path / 'never-run', tmp_path, scratch, 'fixed prompt')
    alias = tmp_path / 'alias'
    alias.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ExecutionError):
        request_choice(tmp_path / 'never-run', alias, tmp_path, 'fixed prompt')


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows fail-closed path')
def test_rejects_live_codex_on_windows_before_launch(tmp_path, monkeypatch):
    from backend.app.localrun import codex_transport

    for key in _BLOCKED_ENV:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(codex_transport, 'run_command',
                        lambda *args, **kwargs: pytest.fail('unexpected Codex process'))
    with pytest.raises(ExecutionError, match='requires POSIX directory ownership'):
        request_choice(tmp_path / 'never-run', tmp_path, tmp_path, 'fixed prompt')
