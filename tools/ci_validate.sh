#!/usr/bin/env bash
set -euo pipefail
bash tests/run.sh
python3 -m unittest discover -s tests -p 'test_transport_unit.py' -v
docker build -f tests/Dockerfile -t vcontrol-audit:tests .
security_args=()
if [[ -n "${TEST_APPARMOR_PROFILE:-}" ]]; then
    security_args+=(--security-opt "apparmor=${TEST_APPARMOR_PROFILE}")
fi
docker run --rm "${security_args[@]}" --cap-drop NET_RAW --cap-drop MKNOD --cap-drop AUDIT_WRITE --cap-drop SETFCAP vcontrol-audit:tests
bash tests/container_smoke.sh
docker run --rm --entrypoint bash vcontrol-audit:tests -c \
    'shellcheck -s bash -e SC1091,SC2034 /usr/local/lib/vcontrol/services/*.sh /usr/local/lib/vcontrol/services/*/run /usr/local/lib/vcontrol/services/*/finish'
