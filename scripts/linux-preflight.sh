#!/usr/bin/env bash
# Local inventory only. Invoke with Bash; the script never installs or starts anything.
set -euo pipefail

fail() { printf 'Preflight: %s\n' "$*" >&2; exit 1; }

case ${1:-} in
    --help) printf 'Usage: bash scripts/linux-preflight.sh [--user-manager]\n'; exit 0 ;;
    ''|--user-manager) (( $# <= 1 )) || fail 'Expected at most one option.' ;;
    *) fail 'Use --help for usage.' ;;
esac

os_release=${AICOMMANDER_OS_RELEASE:-/etc/os-release}
[[ -r "$os_release" ]] || fail 'Linux os-release is unavailable.'
unset ID ID_LIKE VERSION_ID
# os-release is a shell-compatible file supplied by the operating system.
source "$os_release"
case "${ID:-}:${VERSION_ID:-}" in
    fedora:45)
        distro=fedora-45
        package_manager=dnf
        python_default=python3.14
        ;;
    ubuntu:24.04|zorin:18|zorin:18.*)
        distro=${ID}-${VERSION_ID}
        package_manager=apt
        python_default=python3.12
        ;;
    *) fail 'Supported hosts are Fedora 45, Ubuntu 24.04 and Zorin 18.x.' ;;
esac

if [[ -n ${AICOMMANDER_PYTHON:-} ]]; then
    python=$(type -P "$AICOMMANDER_PYTHON") || fail 'The selected Python executable is unavailable.'
else
    python=$(type -P "$python_default" || type -P python3) ||
        fail "Install $python_default or set AICOMMANDER_PYTHON."
fi
python_version=$("$python" -I -c 'import ensurepip, sqlite3, sys, venv; print(*sys.version_info[:2], sep=".")') ||
    fail 'Python needs venv, ensurepip and SQLite. On Ubuntu/Zorin install python3-venv.'
case "$python_version" in
    3.11|3.12|3.13|3.14|3.15) ;;
    *) fail 'AICommander requires Python 3.11–3.15.' ;;
esac

node=$(type -P "${AICOMMANDER_NODE:-$HOME/.local/opt/node24/bin/node}" ||
    { [[ -z ${AICOMMANDER_NODE:-} ]] && type -P node; }) ||
    fail 'Install Node.js 24 LTS or set AICOMMANDER_NODE.'
node_version=$("$node" --version) || fail 'Cannot read the Node.js version.'
[[ "$node_version" =~ ^v24\.[0-9]+\.[0-9]+$ ]] ||
    fail 'This installation profile uses Node.js 24 LTS.'
node_bin=${node%/*}
[[ -x "$node_bin/npm" ]] || fail 'Install npm alongside the selected Node.js executable.'
npm_version=$(PATH="$node_bin:$PATH" "$node_bin/npm" --version) ||
    fail 'Cannot run npm with the selected Node.js.'

if [[ ${1:-} == --user-manager ]]; then
    # "degraded" still has a usable bus. Inspect only the manager's state.
    state=$(systemctl --user is-system-running 2>/dev/null) || true
    case "$state" in
        running|degraded) printf 'user_manager=%s\n' "$state" ;;
        *) fail 'User manager is unavailable. Run from the logged-in Linux user session.' ;;
    esac
fi

printf 'distribution=%s\npackage_manager=%s\npython=%s\npython_version=%s\nnode=%s\nnode_version=%s\nnpm_version=%s\n' \
    "$distro" "$package_manager" "$python" "$python_version" "$node" "$node_version" "$npm_version"
