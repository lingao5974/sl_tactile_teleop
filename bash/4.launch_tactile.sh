#!/usr/bin/env bash
set -eo pipefail
# 仅记录夹爪位置与双触觉形变；真实模式会开启机械臂重力补偿。
source "$(dirname -- "${BASH_SOURCE[0]}")/_common.sh"
daimon_set_python
cd "$DAIMON_ROOT/daimon_tele"
exec "$PYTHON_BIN" -m daimon_tele.tactile_collect \
    --can-name "${CAN_NAME:-can0}" \
    --output-dir "${TACTILE_OUTPUT_DIR:-$DAIMON_ROOT/daimon_tele/data/tactile_pos}" \
    --dev0 "${TACTILE_RIGHT:-M26190174}" --dev1 "${TACTILE_LEFT:-M2625400117}" \
    --target-hz "${TARGET_HZ:-90}" "$@"
