"""枚举 USB 图像设备，通过交互选择保存相机和触觉的位置绑定。"""

import argparse
import os
import re
import shlex
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Device:
    """稳定路径与 USB 序列号，不依赖易变的视频节点编号。"""

    path: str
    serial: str
    label: str
    tactile: bool


def discover_devices(
    by_id: Path = Path("/dev/v4l/by-id"), sysfs: Path = Path("/sys/class/video4linux")
) -> list[Device]:
    """只读取设备属性；不导入触觉 SDK/CUDA，不打开任何视频流。"""
    devices = []
    seen = set()
    for link in sorted(by_id.glob("*-video-index0")):
        try:
            node = link.resolve(strict=True)
            if node in seen:
                continue
            interface = (sysfs / node.name / "device").resolve(strict=True)
            usb = next(parent for parent in interface.parents if (parent / "idVendor").is_file())
            serial = (usb / "serial").read_text().strip()
            product = (usb / "product").read_text().strip()
        except (OSError, StopIteration):
            continue
        if not serial:
            continue
        seen.add(node)
        devices.append(Device(str(link), serial, product, "N160MU2" in product.upper()))
    return devices


def choose_device(title: str, devices: list[Device], input_fn=input) -> Device:
    """由操作者确认设备位置；不会根据枚举顺序猜测左右。"""
    if not devices:
        raise ValueError(f"{title} 没有可选设备，请检查供电与 USB 连接")
    print(f"\n{title}：")
    for number, device in enumerate(devices, 1):
        print(f"  {number}. {device.label} | 序列号 {device.serial}\n     {device.path}")
    while True:
        answer = input_fn("输入编号（q 取消）：").strip()
        if answer.lower() == "q":
            raise KeyboardInterrupt
        if answer.isdecimal() and 1 <= int(answer) <= len(devices):
            return devices[int(answer) - 1]
        print(f"请输入 1 到 {len(devices)} 之间的编号。")


def save_config(path: Path, settings: dict[str, str]) -> None:
    """保留用户其他设置，备份旧配置并以原子替换方式保存。"""
    original = path.read_text() if path.exists() else ""
    pending = dict(settings)
    lines = []
    for line in original.splitlines():
        match = re.match(r"^\s*(?:export\s+)?([A-Z_][A-Z_0-9]*)\s*=", line)
        key = match.group(1) if match else None
        if key in settings:
            if key in pending:
                lines.append(f"{key}={shlex.quote(pending.pop(key))}")
        else:
            lines.append(line)
    lines.extend(f"{key}={shlex.quote(value)}" for key, value in pending.items())
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as output:
            output.write("\n".join(lines) + "\n")
        if path.exists():
            backup = path.with_name(path.name + ".bak")
            shutil.copyfile(path, backup)
            backup.chmod(0o600)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="交互绑定 USB 相机和触觉位置，不使能机械臂")
    parser.add_argument("--list", action="store_true", help="仅列出设备，不写配置")
    parser.add_argument("--profile", choices=("all", "tactile"), default="all", help="全部设备或仅双触觉")
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[2] / "config/local.env")
    args = parser.parse_args(argv)
    try:
        devices = discover_devices()
        cameras = [device for device in devices if not device.tactile]
        tactile = [device for device in devices if device.tactile]
        if args.list:
            for device in devices:
                print(f"{'触觉' if device.tactile else '相机'} | {device.label} | {device.serial} | {device.path}")
            print(f"共 {len(cameras)} 台相机、{len(tactile)} 颗触觉；未写入配置。")
            return 0
        if not sys.stdin.isatty():
            raise ValueError("交互配置请在本机终端运行；查看清单使用 --list")
        if len(tactile) < 2 or (args.profile == "all" and len(cameras) < 2):
            raise ValueError(
                "需要两颗触觉；完整模式还需要两台相机。可先使用 --list 排查，精简采集可加 --profile tactile"
            )
        settings = {"PYTHON_BIN": sys.executable, "CAMERA_BACKEND": "libuvc"}
        if args.profile == "all":
            front = choose_device("选择前相机", cameras)
            left = choose_device("选择左相机", [device for device in cameras if device != front])
            settings.update(CAMERA_F=front.path, CAMERA_L=left.path)
        right = choose_device("选择右手触觉", tactile)
        left = choose_device("选择左手触觉", [device for device in tactile if device != right])
        settings.update(TACTILE_RIGHT=right.serial, TACTILE_LEFT=left.serial)
        print("\n即将保存：")
        for key, value in settings.items():
            print(f"  {key}={value}")
        if input("保存以上绑定？[y/N] ").strip().lower() not in {"y", "yes"}:
            print("已取消，原配置未修改。")
            return 0
        save_config(args.output, settings)
        print(f"已保存到 {args.output}；其他 CAN/存储配置保留，旧配置备份为同名 .bak 文件。")
        print("下一步：bash bash/1.activate_can.sh && bash bash/3.launch_collect.sh --check-only")
        return 0
    except (KeyboardInterrupt, EOFError):
        print("\n已取消，原配置未修改。")
        return 130
    except (OSError, ValueError) as exc:
        print(f"设备配置失败: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
