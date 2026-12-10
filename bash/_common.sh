#!/usr/bin/env bash
# 启动入口共用的路径、本机配置和 Python 选择，不执行设备操作。
DAIMON_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
DAIMON_ENV_FILE="${DAIMON_ENV_FILE:-$DAIMON_ROOT/config/local.env}"
if [[ -f "$DAIMON_ENV_FILE" ]]; then
    set -a
    source "$DAIMON_ENV_FILE"
    set +a
fi
export PYTHONNOUSERSITE=1

daimon_set_python() {
    if [[ -z "${PYTHON_BIN:-}" ]]; then
        local daimon_conda_python="${CONDA_ROOT:-$HOME/anaconda3}/envs/daimeng/bin/python"
        if [[ -n "${VIRTUAL_ENV:-}" && -x "$VIRTUAL_ENV/bin/python" ]]; then
            PYTHON_BIN="$VIRTUAL_ENV/bin/python"
        elif [[ -n "${CONDA_PREFIX:-}" && "${CONDA_DEFAULT_ENV:-}" != "base" && -x "$CONDA_PREFIX/bin/python" ]]; then
            PYTHON_BIN="$CONDA_PREFIX/bin/python"
        elif [[ -x "$daimon_conda_python" ]]; then
            PYTHON_BIN="$daimon_conda_python"
        else
            PYTHON_BIN="$(command -v python || command -v python3 || true)"
        fi
    fi
    if [[ ! -x "$PYTHON_BIN" ]]; then
        echo "找不到 Python，请在 config/local.env 设置 PYTHON_BIN，见 docs/SETUP.md。" >&2
        return 1
    fi
}
