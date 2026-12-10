#!/usr/bin/env python3

import argparse
import sys
import time
from contextlib import ExitStack
from pathlib import Path

from .camera import build_camera_source
from .config import AppConfig, CameraConfig, RobotConfig, TactileConfig
from .keyboard import raw_terminal, read_key
from .recorder import EpisodeRecorder, RecordingError
from .robot import build_robot
from .tactile import build_tactile_source


def parse_args():
    parser = argparse.ArgumentParser(description="松灵机械臂遥操作数据采集程序")
    parser.add_argument("--output-dir", type=Path, default=Path("./data"))
    parser.add_argument("--mock", action="store_true", help="使用模拟机械臂、相机和触觉数据")
    parser.add_argument("--duration", type=float, default=0.0, help="mock/自动测试时采集秒数，0 表示只用按键控制")
    parser.add_argument("--can-name", type=str, default="can_left")
    parser.add_argument("--home-duration", type=float, default=5.0)
    parser.add_argument("--topic-f", type=str, default="/camera_f/color/image_raw")
    parser.add_argument("--topic-l", type=str, default="/camera_l/color/image_raw")
    parser.add_argument("--camera-backend", choices=("ros", "usb", "libuvc"), default="ros")
    parser.add_argument("--camera-f", default=CameraConfig.device_f, help="前相机 USB 设备路径")
    parser.add_argument("--camera-l", default=CameraConfig.device_l, help="左相机 USB 设备路径")
    parser.add_argument("--check-only", action="store_true", help="检查真实传感器和机械臂反馈，不使能、不运动、不录制")
    parser.add_argument("--dev0", type=str, default="0")
    parser.add_argument("--dev1", type=str, default="6")
    parser.add_argument("--target-hz", type=float, default=90.0)
    parser.add_argument("--backend", type=str, default="cuda")
    parser.add_argument("--sensor-wait-timeout", type=float, default=30.0, help="按 s 后等待相机和触觉首帧的超时时间")
    return parser.parse_args()


def build_config(args) -> AppConfig:
    return AppConfig(
        output_dir=args.output_dir,
        mock=args.mock,
        robot=RobotConfig(
            can_name=args.can_name, home_duration_s=args.home_duration, enable_on_connect=not args.check_only
        ),
        camera=CameraConfig(
            topic_f=args.topic_f,
            topic_l=args.topic_l,
            backend=args.camera_backend,
            device_f=args.camera_f,
            device_l=args.camera_l,
        ),
        tactile=TactileConfig(dev0=args.dev0, dev1=args.dev1, target_hz=args.target_hz, backend=args.backend),
    )


def check_startup(config):
    """使能机械臂前检查迁移所需文件和 CAN，避免启动到一半才报错。"""

    if config.mock:
        return
    root = Path(__file__).resolve().parents[2]
    required = (
        root / "piper_gravity/gravity/piper_pinocchio.py",
        root / "piper_gravity/gravity" / config.robot.urdf_path,
    )
    errors = [f"缺少重力补偿文件: {path}" for path in required if not path.is_file()]
    interface = Path("/sys/class/net") / config.robot.can_name
    if not interface.exists():
        errors.append(f"CAN 接口 {config.robot.can_name} 不存在，请先运行 bash/1.activate_can.sh")
    elif not (int((interface / "flags").read_text().strip(), 16) & 1):
        errors.append(f"CAN 接口 {config.robot.can_name} 未启用，请先运行 bash/1.activate_can.sh")
    if errors:
        raise RuntimeError("\n".join(errors))


def main() -> int:
    args = parse_args()
    config = build_config(args)
    try:
        check_startup(config)
        robot = build_robot(config.robot, config.mock)
        # 模型初始化也放在使能之前，损坏或不兼容的文件应直接阻止启动。
        if not config.mock:
            robot._ensure_pinocchio()
        camera = build_camera_source(config.camera, config.mock)
        tactile = build_tactile_source(config.tactile, config.mock)
        recorder = EpisodeRecorder(config, robot, camera, tactile)
        with ExitStack() as cleanup:
            cleanup.callback(camera.stop)
            cleanup.callback(tactile.stop)
            cleanup.callback(lambda: robot.piper.DisconnectPort() if getattr(robot, "piper", None) else None)
            cleanup.callback(robot.close)
            cleanup.callback(recorder.stop)
            camera.start()
            tactile.start()
            if not wait_all_sensors_ready(recorder, args.sensor_wait_timeout):
                return 2
            robot.connect()
            if getattr(args, "check_only", False):
                print(f"[检查] 所有传感器就绪；机械臂反馈: {robot.get_state()}", flush=True)
                print("[检查] 完成，未使能机械臂、未发送运动指令。", flush=True)
                return 0
            print("按 s 创建 episode 并回初始位；按 Enter 开始/结束采集；按 e 保存退出。")
            if args.duration > 0:
                return run_auto_episode(args.duration, robot, recorder, args.sensor_wait_timeout)
            return run_keyboard_loop(robot, recorder, args.sensor_wait_timeout)
    except KeyboardInterrupt:
        print("\n采集已停止。", flush=True)
        return 130
    except RecordingError as exc:
        print(exc, file=sys.stderr, flush=True)
        return 4
    except Exception as exc:
        print(f"启动或采集失败: {exc}", file=sys.stderr, flush=True)
        return 1


def run_auto_episode(duration_s: float, robot, recorder: EpisodeRecorder, sensor_wait_timeout: float) -> int:
    """自动跑一段采集，主要用于 mock 测试。"""

    episode = recorder.prepare_episode()
    print(f"创建保存目录: {episode}")
    robot.set_gravity_compensation(False)
    robot.move_home()
    if not wait_all_sensors_ready(recorder, sensor_wait_timeout):
        return 2
    robot.set_gravity_compensation(True)
    try:
        recorder.start()
    except (RuntimeError, TimeoutError) as exc:
        robot.set_gravity_compensation(False)
        print(f"开始采集前的触觉复位或传感器检查失败，取消本次采集: {exc}", flush=True)
        return 3
    print("开始采集。")
    time.sleep(duration_s)
    recorder.stop()
    robot.set_gravity_compensation(False)
    robot.move_home()
    print("采集结束并保存。")
    return 0


def run_keyboard_loop(robot, recorder: EpisodeRecorder, sensor_wait_timeout: float) -> int:
    """进入交互界面即开启手推示教，录制仍由按键控制。"""

    episode_ready = False
    # 重力补偿循环持续释放夹爪；等待开始录制时也允许手动拖动。
    robot.set_gravity_compensation(True)
    print("手推示教已启动：重力补偿运行，夹爪失能；尚未开始记录。", flush=True)
    with raw_terminal():
        while True:
            if recorder.recording and isinstance(recorder.error, BaseException):
                robot.set_gravity_compensation(False)
                try:
                    recorder.stop()
                except RecordingError as exc:
                    print(f"\n{exc}。相机恢复后按 s 创建新 episode。", flush=True)
                episode_ready = False
            key = read_key(0.05)
            if key is None:
                continue
            if key == "s" and not recorder.recording:
                robot.set_gravity_compensation(False)
                episode = recorder.prepare_episode()
                print(f"\n创建保存目录: {episode}")
                print("机械臂回初始位...")
                robot.move_home()
                if not wait_all_sensors_ready(recorder, sensor_wait_timeout):
                    print("传感器数据未就绪，请检查设备连接后重新按 s。")
                    episode_ready = False
                    continue
                episode_ready = True
                print("已回初始位，按 Enter 开始采集。")
            elif key == "enter" and not recorder.recording:
                if not episode_ready:
                    episode = recorder.prepare_episode()
                    print(f"\n未按 s，已自动创建保存目录: {episode}")
                    episode_ready = True
                robot.set_gravity_compensation(True)
                try:
                    recorder.start()
                except (RuntimeError, TimeoutError) as exc:
                    robot.set_gravity_compensation(False)
                    print(f"\n开始采集前的触觉复位或传感器检查失败，本次未开始采集: {exc}", flush=True)
                    continue
                print("\n开始采集，再按 Enter 结束本段并回初始位。")
            elif key == "enter" and recorder.recording:
                robot.set_gravity_compensation(False)
                robot.move_home()
                recorder.stop()
                print("\n采集完成，机械臂回初始位...")
                print("已保存当前 episode，按 e 退出或按 s 开新 episode。")
            elif key == "e":
                if recorder.recording:
                    recorder.stop()
                print("\n停止记录并退出。")
                return 0
            elif key == "\x03":
                print("\n收到 Ctrl+C，退出。")
                return 130


def wait_all_sensors_ready(recorder: EpisodeRecorder, timeout_s: float) -> bool:
    """等待两路相机和两路触觉都有数据返回。"""

    camera_names = ("camera_f", "camera_l")
    tactile_names = (recorder.config.tactile.name0, recorder.config.tactile.name1)
    deadline = time.perf_counter() + max(0.1, timeout_s)
    last_print_t = 0.0
    print("等待相机和触觉传感器数据返回...", flush=True)
    while time.perf_counter() < deadline:
        missing = []
        for name in camera_names:
            if recorder.camera.latest_fresh(name) is None:
                missing.append(name)
        for name in tactile_names:
            packet = recorder.tactile.latest(name)
            if packet is None or time.perf_counter() - packet.timestamp > 1.0:
                missing.append(name)
        if not missing:
            print("相机和触觉传感器数据已就绪。", flush=True)
            return True
        now = time.perf_counter()
        if now - last_print_t >= 1.0:
            print(f"仍在等待数据: {', '.join(missing)}", flush=True)
            last_print_t = now
        time.sleep(0.02)
    print("等待传感器数据超时。", flush=True)
    return False


if __name__ == "__main__":
    sys.exit(main())
