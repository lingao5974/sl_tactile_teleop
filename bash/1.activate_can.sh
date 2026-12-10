#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/_common.sh"

# 默认按接口名或唯一 CAN 模块识别，换 USB 插口后无需改脚本。
# 多模块时可用 CAN_USB_PORT 明确指定 USB 位置。
CAN_USB_PORT="${CAN_USB_PORT:-}"
CAN_NAME="${CAN_NAME:-can0}"
CAN_BITRATE="${CAN_BITRATE:-1000000}"
found=""
interfaces=()
for entry in /sys/class/net/*; do
    [[ -f "$entry/type" && "$(cat "$entry/type")" == "280" ]] || continue
    interfaces+=("${entry##*/}")
    device_path="$(readlink -f "$entry/device")"
    if [[ -n "$CAN_USB_PORT" && "${device_path##*/}" == "$CAN_USB_PORT" ]]; then
        found="${entry##*/}"
        break
    fi
done
if [[ -z "$CAN_USB_PORT" ]]; then
    for interface in "${interfaces[@]}"; do
        [[ "$interface" != "$CAN_NAME" ]] || found="$interface"
    done
    if [[ -z "$found" && ${#interfaces[@]} -eq 1 ]]; then
        found="${interfaces[0]}"
    fi
fi
if [[ -z "$found" ]]; then
    echo "无法确定 CAN 模块（接口: ${interfaces[*]:-无}，USB 指定: ${CAN_USB_PORT:-未指定}），请检查连接或设置 CAN_USB_PORT。" >&2
    exit 1
fi
if [[ "$found" != "$CAN_NAME" && -e "/sys/class/net/$CAN_NAME" ]]; then
    echo "$CAN_NAME 已被另一个接口占用，停止修改。" >&2
    exit 1
fi
details="$(ip -details link show dev "$found")"
flags="$(cat "/sys/class/net/$found/flags")"
if [[ "$found" == "$CAN_NAME" ]] && (( flags & 1 )) && [[ "$details" =~ bitrate[[:space:]]$CAN_BITRATE[[:space:]] ]]; then
    echo "$CAN_NAME 已启用，波特率 $CAN_BITRATE。"
    exit 0
fi
privilege=()
if (( EUID != 0 )); then
    sudo -v
    privilege=(sudo)
fi
"${privilege[@]}" ip link set dev "$found" down
"${privilege[@]}" ip link set dev "$found" type can bitrate "$CAN_BITRATE"
if [[ "$found" != "$CAN_NAME" ]]; then
    "${privilege[@]}" ip link set dev "$found" name "$CAN_NAME"
fi
"${privilege[@]}" ip link set dev "$CAN_NAME" up
ip -details link show dev "$CAN_NAME"
