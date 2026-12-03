import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

import pytest


BASH = shutil.which("bash")
SCRIPT = Path(__file__).resolve().parents[1] / "scripts/linux-preflight.sh"

pytestmark = pytest.mark.skipif(
    os.name != "posix" or BASH is None, reason="requires POSIX and Bash"
)


def run_preflight(tmp_path, distro, version, *, node_version="v24.20.0", args=(), overrides=None):
    release = tmp_path / "os-release"
    release.write_text(f"ID={distro}\nVERSION_ID={shlex.quote(version)}\n", encoding="utf-8")
    # A path with a space also exercises the path used by systemd launchers.
    bin_dir = tmp_path / "test bin"
    bin_dir.mkdir()
    for name, output in {"node": node_version, "npm": "11.12.0", "systemctl": "degraded"}.items():
        command = bin_dir / name
        exit_code = 1 if name == "systemctl" else 0
        command.write_text(
            f"#!/bin/sh\nprintf '%s\\n' {shlex.quote(output)}\nexit {exit_code}\n",
            encoding="utf-8",
        )
        command.chmod(0o700)

    env = {
        "HOME": str(tmp_path),
        "PATH": f"{bin_dir}{os.pathsep}{os.defpath}",
        "AICOMMANDER_OS_RELEASE": str(release),
        "AICOMMANDER_PYTHON": sys.executable,
        "AICOMMANDER_NODE": str(bin_dir / "node"),
    }
    env.update(overrides or {})
    return subprocess.run([BASH, str(SCRIPT), *args], env=env, capture_output=True, text=True)


@pytest.mark.parametrize(
    ("distro", "version", "manager"),
    [("fedora", "45", "dnf"), ("ubuntu", "24.04", "apt"), ("zorin", "18.2", "apt")],
)
def test_selects_supported_linux_runtime(tmp_path, distro, version, manager):
    result = run_preflight(tmp_path, distro, version)
    assert result.returncode == 0, result.stderr
    assert f"distribution={distro}-{version}\n" in result.stdout
    assert f"package_manager={manager}\n" in result.stdout
    assert f"python={sys.executable}\n" in result.stdout
    assert "node_version=v24.20.0\n" in result.stdout


@pytest.mark.parametrize(
    ("distro", "version", "node_version", "overrides", "error"),
    [
        ("ubuntu", "22.04", "v24.20.0", {}, "Supported hosts"),
        ("fedora", "45", "v18.19.0", {}, "Node.js 24 LTS"),
        ("fedora", "45", "v24.20.0", {"AICOMMANDER_PYTHON": "/missing"}, "Python executable"),
        ("fedora", "45", "v24.20.0", {"AICOMMANDER_NODE": "/missing"}, "AICOMMANDER_NODE"),
    ],
)
def test_preflight_reports_unsupported_or_missing_runtime(
    tmp_path, distro, version, node_version, overrides, error
):
    result = run_preflight(tmp_path, distro, version, node_version=node_version, overrides=overrides)
    assert result.returncode == 1
    assert error in result.stderr


def test_degraded_systemd_user_manager_is_reachable(tmp_path):
    result = run_preflight(tmp_path, "fedora", "45", args=("--user-manager",))
    assert result.returncode == 0, result.stderr
    assert "user_manager=degraded\n" in result.stdout
