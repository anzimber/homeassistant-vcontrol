#!/usr/bin/env bash
set -euo pipefail
repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
# The selected device must override a legacy path and network tty string.
TEST_TTY=192.0.2.1:3000 TEST_SERIAL_DEVICE=/dev/null timeout 5 bash "${repo_root}/tests/test_vcontrold_run.sh"
# A missing legacy local device must not silently wait for broad device access.
if TEST_TTY=/dev/vcontrol-test-not-present timeout 5 bash "${repo_root}/tests/test_vcontrold_run.sh" >/dev/null 2>&1; then
    echo 'FAIL: missing legacy device unexpectedly accepted' >&2
    exit 1
else
    rc=$?
    [[ "${rc}" != 124 ]] || { echo 'FAIL: missing legacy device caused a hang' >&2; exit 1; }
fi
printf 'PASS: %s\n' "$(basename "$0")"
