#!/usr/bin/env bash
set -euo pipefail
repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
source "${repo_root}/tests/lib/assert.sh"
tmp_dir=$(mktemp -d)
trap 'rm -rf "${tmp_dir}"' EXIT
export RUNTIME_DIR=${tmp_dir}
echo 300 > "${tmp_dir}/health_max_age"
touch "${tmp_dir}/last_success"
bash "${repo_root}/vcontrold/rootfs/etc/services.d/healthcheck.sh" || fail "fresh MQTT publication should be healthy"
touch -d '10 minutes ago' "${tmp_dir}/last_success"
if bash "${repo_root}/vcontrold/rootfs/etc/services.d/healthcheck.sh"; then
    fail "stale MQTT publication should be unhealthy"
fi
rm "${tmp_dir}/last_success"
if bash "${repo_root}/vcontrold/rootfs/etc/services.d/healthcheck.sh"; then
    fail "no MQTT publication should be unhealthy"
fi
touch "${tmp_dir}/started"
bash "${repo_root}/vcontrold/rootfs/etc/services.d/healthcheck.sh" || fail "first poll should get its startup budget"
mkdir -p "${tmp_dir}/poll_groups/3600"
echo 300 > "${tmp_dir}/poll_groups/3600/health_max_age"
bash "${repo_root}/vcontrold/rootfs/etc/services.d/healthcheck.sh" || fail "poll group should receive its startup budget"
touch -d '10 minutes ago' "${tmp_dir}/started"
if bash "${repo_root}/vcontrold/rootfs/etc/services.d/healthcheck.sh"; then
    fail "startup grace must expire without a first publication"
fi
# Slow groups cannot remain healthy indefinitely without an initial result.
echo 7200 > "${tmp_dir}/poll_groups/3600/health_max_age"
echo 180 > "${tmp_dir}/startup_max_age"
touch "${tmp_dir}/last_success"
touch -d '4 minutes ago' "${tmp_dir}/started"
if bash "${repo_root}/vcontrold/rootfs/etc/services.d/healthcheck.sh"; then
    fail "slow group's startup budget must expire"
fi
touch "${tmp_dir}/poll_groups/3600/last_success"
# The new subscriber heartbeat must also be fresh.
touch "${tmp_dir}/started" "${tmp_dir}/last_success" "${tmp_dir}/subscriber_required" "${tmp_dir}/subscriber_alive"
bash "${repo_root}/vcontrold/rootfs/etc/services.d/healthcheck.sh" || fail "healthy publisher and subscriber"
touch -d '2 minutes ago' "${tmp_dir}/subscriber_alive"
if bash "${repo_root}/vcontrold/rootfs/etc/services.d/healthcheck.sh"; then
    fail "stale subscriber should be unhealthy"
fi
printf 'PASS: %s\n' "$(basename "$0")"
