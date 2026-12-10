#!/usr/bin/env bash
set -eo pipefail
# 只执行离线测试，不连接传感器或机械臂。
source "$(dirname -- "${BASH_SOURCE[0]}")/../bash/_common.sh"
daimon_set_python
cd "$DAIMON_ROOT/daimon_tele"
exec "$PYTHON_BIN" -m pytest test "$@"
