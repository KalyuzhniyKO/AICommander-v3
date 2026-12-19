"""Bounded transport to a trusted, already authenticated Codex executable."""
import json
import os
from pathlib import Path
import tempfile
import threading

from ..execution import CommandSpec, ExecutionError
from ..execution.executor import _no_links
from ..execution.process import clean_environment, run_command
from ..execution.redaction import Redactor

_MAX_PROMPT_BYTES = 4096
_BLOCKED_ENV = ('OPENAI_API_KEY', 'CODEX_API_KEY', 'OPENAI_BASE_URL', 'OPENAI_API_BASE')


def request_choice(codex: Path, codex_home: Path, scratch: Path, prompt: str,
                   *, timeout_seconds: int = 90, output_schema: dict | None = None) -> str:
    if any(os.environ.get(key) for key in _BLOCKED_ENV):
        raise ExecutionError('Remove API keys and endpoint overrides for subscription-only operation')
    if not isinstance(prompt, str) or not prompt or len(prompt.encode('utf-8')) > _MAX_PROMPT_BYTES:
        raise ExecutionError('Codex pilot prompt exceeds its bound')
    _check_private_directory(scratch)
    _check_private_directory(codex_home)
    if not codex.is_absolute() or not codex_home.is_absolute() or not codex_home.is_dir():
        raise ExecutionError('Supply absolute paths to the trusted Codex CLI and login directory')
    try:
        executable = codex.resolve(strict=True)
    except OSError:
        raise ExecutionError('Trusted Codex executable not found') from None
    file_info = executable.stat()
    trusted_owners = {0, os.getuid()} if hasattr(os, 'getuid') else {file_info.st_uid}
    if (not executable.is_file() or not os.access(executable, os.X_OK)
            or file_info.st_mode & 0o022 or file_info.st_uid not in trusted_owners):
        raise ExecutionError('Trusted Codex executable is not executable')
    if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 90:
        raise ExecutionError('Codex child timeout is outside the pilot bound')
    binary_identity = (file_info.st_dev, file_info.st_ino, file_info.st_size, file_info.st_mtime_ns)
    cancel = threading.Event()
    with tempfile.TemporaryDirectory(prefix='codex-fixture-', dir=scratch) as tmp:
        cwd = Path(tmp)
        env = clean_environment(cwd)
        env.update(CODEX_HOME=str(codex_home), PATH=os.defpath)
        def invoke(name, args, timeout):
            _no_links(cwd)
            info = executable.stat()
            if (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns) != binary_identity:
                raise ExecutionError('Trusted Codex executable changed during preflight')
            result = run_command('codex-pilot', name,
                CommandSpec((str(executable), *args), timeout, 65536),
                cwd, env, cancel, Redactor())
            if (result.outcome != 'exited' or result.exit_code != 0 or
                    result.output_truncated):
                raise ExecutionError('Codex did not complete the subscription-only pilot')
            return result

        login = invoke('codex-login', ('login', 'status'), 10)
        lines = (login.stdout + '\n' + login.stderr).splitlines()
        modes = {line.strip() for line in lines if line.strip().startswith('Logged in using ')}
        if modes != {'Logged in using ChatGPT'}:
            raise ExecutionError('Codex must already be logged in using ChatGPT')
        output = cwd / 'proposal.json'
        output_args = ()
        if output_schema is not None:
            schema_file = cwd / 'schema.json'
            schema_file.write_text(json.dumps(output_schema), encoding='utf-8')
            output_args = ('--output-schema', str(schema_file))
        invoke('codex-proposal', (
            '--ask-for-approval', 'never', 'exec', '--ignore-user-config',
            '--ignore-rules', '--ephemeral', '--sandbox', 'read-only',
            '--skip-git-repo-check', '--cd', str(cwd),
            '--disable', 'shell_tool', '--disable', 'apps', '--disable', 'plugins',
            '--disable', 'hooks', '-c', 'model_provider="openai"',
            '-c', 'model_reasoning_effort="low"', '-c', 'project_doc_max_bytes=0',
            '-c', 'web_search="disabled"',
            '--output-last-message', str(output), *output_args, prompt,
        ), timeout_seconds)
        if output.is_symlink() or not output.is_file() or output.stat().st_size > 4096:
            raise ExecutionError('Codex proposal file is missing or exceeds its bound')
        try:
            return output.read_text(encoding='utf-8')
        except (OSError, UnicodeError):
            raise ExecutionError('Codex proposal file is not readable UTF-8') from None


def _check_private_directory(path: Path) -> None:
    if os.name != "posix":
        raise ExecutionError("The Codex pilot requires POSIX directory ownership checks")
    if not path.is_absolute():
        raise ExecutionError('Use absolute local directories for the pilot')
    _no_links(path)
    info = path.stat()
    if (not path.is_dir() or info.st_mode & 0o022
            or (hasattr(os, 'getuid') and info.st_uid != os.getuid())):
        raise ExecutionError('Codex pilot directories must be controlled by the current user')
