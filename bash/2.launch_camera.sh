#!/usr/bin/env bash
set -eo pipefail

# 使用项目内的双相机配置，避免启动工作区中不存在的第三台相机。
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
CAMERA_WS="${CAMERA_WS:-$HOME/cobot_magic/camera_ws}"
if [[ ! -f "$CAMERA_WS/devel/setup.bash" ]]; then
    echo "找不到相机工作区: $CAMERA_WS/devel/setup.bash" >&2
    exit 1
fi
source "$CAMERA_WS/devel/setup.bash"
# ROS Noetic 使用系统 Python，避免被 Conda 的解释器覆盖。
exec /usr/bin/python3 /opt/ros/noetic/bin/roslaunch "$SCRIPT_DIR/dual_camera.launch" "$@"
