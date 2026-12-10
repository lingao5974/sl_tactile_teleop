#!/usr/bin/env bash
set -eo pipefail

# 从任意目录启动，使用本机 daimeng 环境和 USB 双相机。
source "$(dirname -- "${BASH_SOURCE[0]}")/_common.sh"
daimon_set_python
camera_args=()
[[ -z "${CAMERA_F:-}" ]] || camera_args+=(--camera-f "$CAMERA_F")
[[ -z "${CAMERA_L:-}" ]] || camera_args+=(--camera-l "$CAMERA_L")
cd "$DAIMON_ROOT/daimon_tele"
exec "$PYTHON_BIN" -m daimon_tele.teleop_collect \
    --can-name "${CAN_NAME:-can0}" --output-dir "${OUTPUT_DIR:-$DAIMON_ROOT/daimon_tele/data}" \
    --camera-backend "${CAMERA_BACKEND:-libuvc}" "${camera_args[@]}" \
    --dev0 "${TACTILE_RIGHT:-M26190174}" --dev1 "${TACTILE_LEFT:-M2625400117}" \
    --target-hz "${TARGET_HZ:-90}" "$@"
