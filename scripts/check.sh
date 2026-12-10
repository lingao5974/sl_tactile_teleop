#!/usr/bin/env bash
set -eo pipefail
# 项目统一质量入口；无硬件连接，不执行真实采集。
source "$(dirname -- "${BASH_SOURCE[0]}")/../bash/_common.sh"
daimon_set_python
cd "$DAIMON_ROOT"
"$PYTHON_BIN" -m ruff check .
"$PYTHON_BIN" -m ruff format --check .
for file in bash/*.sh scripts/*.sh; do
    bash -n "$file"
done
"$PYTHON_BIN" -m pytest -c daimon_tele/pyproject.toml daimon_tele/test -q
