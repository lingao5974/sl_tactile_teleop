#!/usr/bin/env bash
set -eo pipefail
# 仅枚举设备和保存位置绑定，不开启视频流，不连接或使能机械臂。
source "$(dirname -- "${BASH_SOURCE[0]}")/_common.sh"
daimon_set_python
exec "$PYTHON_BIN" -m daimon_tele.configure_devices \
    --output "$DAIMON_ENV_FILE" "$@"
