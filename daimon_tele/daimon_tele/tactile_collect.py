#!/usr/bin/env python3

"""开启机械臂重力补偿，仅采集夹爪开合位置和双触觉 defm 视频。"""

import argparse
import csv
import math
import queue
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from .config import RobotConfig, TactileConfig
from .keyboard import raw_terminal, read_key
from .robot import build_robot
from .tactile import build_tactile_source


def deformation_to_frame(flow):
    """将二维形变场绘制成 SDK demo 风格的黑底绿色箭头图。"""

    import cv2

    flow = np.asarray(flow, dtype=np.float32)
    if flow.ndim != 3 or flow.shape[2] != 2 or not flow.size or not np.isfinite(flow).all():
        raise ValueError("defm 必须是有效的 H×W×2 形变场")
    height, width = flow.shape[:2]
    canvas = np.zeros((height, width, 3), dtype=np.uint8)
    # 与已有遥操作采集保持一致：每 16 像素一个箭头，位移放大 20 倍。
    ys, xs = np.mgrid[8:height:16, 8:width:16]
    vectors = flow[ys, xs] * 20.0
    lengths = np.linalg.norm(vectors, axis=2)
    mask = lengths > 0.5
    if not np.any(mask):
        return canvas
    vectors, lengths = vectors[mask], lengths[mask]
    start = np.stack([xs[mask], ys[mask]], axis=1).astype(np.int32)
    end = (start + vectors).astype(np.int32)
    angle = np.deg2rad(25.0)
    cos_v, sin_v = np.cos(angle), np.sin(angle)
    unit = vectors / (lengths[:, None] + 1e-6)
    vx, vy = unit[:, 0], unit[:, 1]
    tip_length = (lengths * 0.3)[:, None]
    tip1 = end - (np.stack([cos_v * vx + sin_v * vy, -sin_v * vx + cos_v * vy], axis=1) * tip_length).astype(np.int32)
    tip2 = end - (np.stack([cos_v * vx - sin_v * vy, sin_v * vx + cos_v * vy], axis=1) * tip_length).astype(np.int32)
    paths = np.stack([tip1, end, start, end, tip2], axis=1)
    cv2.polylines(canvas, list(paths), False, (0, 255, 0), 1, cv2.LINE_AA)
    return canvas


class PassiveGripper:
    """机械臂保持重力补偿，夹爪失能，仅读取夹爪位置用于记录。"""

    def __init__(self, can_name="can_left", mock=False):
        self.can_name = can_name
        self.mock = mock
        self.piper = None
        self.robot = None

    def connect(self):
        # 重力补偿与夹爪共用同一条 SDK/CAN 连接，不启动整臂数据记录器。
        self.robot = build_robot(RobotConfig(can_name=self.can_name), self.mock)
        self.robot.connect()
        self.piper = getattr(self.robot, "piper", None)
        self.release()
        self.robot.set_gravity_compensation(True)

    def release(self):
        """夹爪失能，目标力矩为零；不发送位置保持或回零指令。"""

        if self.piper is not None:
            self.piper.GripperCtrl(gripper_angle=0, gripper_effort=0, gripper_code=0x00, set_zero=0)

    def read(self):
        """返回反馈时间戳和夹爪开合位置（米），无有效反馈时拒绝记录。"""

        self.release()
        if self.mock:
            return time.time(), 0.03 + 0.01 * math.sin(time.perf_counter())
        msg = self.piper.GetArmGripperMsgs()
        timestamp = float(msg.time_stamp)
        if timestamp <= 0 or time.time() - timestamp > 1.0:
            raise RuntimeError("夹爪位置反馈缺失或超过 1 秒未更新，请检查 CAN 连接")
        state = msg.gripper_state
        if state.foc_status.driver_enable_status:
            raise RuntimeError("夹爪尚未失能，请停止其他夹爪控制程序")
        # SDK 行程单位为 0.001mm，除以 1e6 后得到米。
        return timestamp, float(state.grippers_angle) / 1e6

    def close(self):
        robot, self.robot = self.robot, None
        if self.piper is None and robot is not None:
            # connect 中途失败时，也要释放已打开的 CAN 连接。
            self.piper = getattr(robot, "piper", None)
        try:
            if robot is not None:
                # 先停止补偿并按原控制器流程短暂保持当前位置，再断开 CAN。
                robot.close()
        finally:
            if self.piper is not None:
                try:
                    self.release()
                finally:
                    self.piper.DisconnectPort()
                    self.piper = None


class TactilePositionRecorder:
    """后台逐条保存位置及左右 defm MP4，写盘跟不上时明确报错。"""

    def __init__(self, output_dir, names, queue_size=180, target_hz=90.0):
        self.names = names
        self.target_hz = target_hz
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        self.episode_dir = Path(output_dir) / f"episode_{stamp}"
        for name in names:
            (self.episode_dir / "tactile_videos" / name).mkdir(parents=True, exist_ok=False)
        self._queue = queue.Queue(maxsize=queue_size)
        self._stop = threading.Event()
        self._error = None
        self.sample_count = 0
        self.saved_count = 0
        self._thread = threading.Thread(target=self._write_loop, daemon=True)
        self._thread.start()

    def submit(self, timestamp, gripper, packets):
        if self._error is not None:
            raise RuntimeError(f"触觉数据写盘失败: {self._error}") from self._error
        try:
            self._queue.put_nowait((self.sample_count, timestamp, gripper, packets))
        except queue.Full as exc:
            raise RuntimeError("视频写盘速度不足，缓存已满；已接收的数据将保存，请降低 --target-hz") from exc
        self.sample_count += 1

    def stop(self):
        """等待已接收的样本写完并封装 MP4，再核对视频帧数。"""

        self._stop.set()
        self._thread.join()
        if self._error is not None:
            raise RuntimeError(
                f"触觉数据写盘失败，仅保存 {self.saved_count}/{self.sample_count} 条: {self._error}"
            ) from self._error
        if self.saved_count:
            import cv2

            for name in self.names:
                path = self.episode_dir / self._video_path(name)
                video = cv2.VideoCapture(str(path))
                try:
                    if not video.isOpened() or int(video.get(cv2.CAP_PROP_FRAME_COUNT)) != self.saved_count:
                        raise RuntimeError(f"触觉视频帧数与 {self.saved_count} 条位置记录不一致: {path}")
                finally:
                    video.release()

    @staticmethod
    def _video_path(name):
        return Path("tactile_videos") / name / "defm.mp4"

    def _prepare_frames(self, packets):
        """先准备整条样本的左右形变帧，避免形变缺失时只写入部分视频。"""

        return {name: deformation_to_frame(packets[name].deformation) for name in self.names}

    def _write_loop(self):
        video_writers = {}
        video_shapes = {}
        try:
            import cv2

            path = self.episode_dir / "tactile_pos.csv"
            with path.open("w", newline="", encoding="utf-8") as output:
                writer = csv.writer(output)
                writer.writerow(["index", "pos"])
                output.flush()
                while not self._stop.is_set() or not self._queue.empty():
                    try:
                        index, _, gripper, packets = self._queue.get(timeout=0.05)
                    except queue.Empty:
                        continue
                    _, pos = gripper
                    row = [index, f"{pos:.9f}"]
                    frames = self._prepare_frames(packets)
                    for key, frame in frames.items():
                        height, width = frame.shape[:2]
                        if height % 2 or width % 2:
                            raise ValueError(f"{key} 视频图像宽高必须是偶数，当前为 {width}×{height}")
                        if key not in video_writers:
                            path = self.episode_dir / self._video_path(key)
                            video_writer = cv2.VideoWriter(
                                str(path), cv2.VideoWriter_fourcc(*"mp4v"), self.target_hz, (width, height)
                            )
                            if not video_writer.isOpened():
                                video_writer.release()
                                raise OSError(f"无法创建触觉视频: {path}")
                            video_writers[key] = video_writer
                            video_shapes[key] = frame.shape
                        if frame.shape != video_shapes[key]:
                            raise ValueError(f"{key} 视频图像尺寸在采集中发生变化")
                    # 左右 defm 视频每条样本各写一帧，帧号就是 CSV 的 index，从 0 开始。
                    for key, frame in frames.items():
                        video_writers[key].write(frame)
                    writer.writerow(row)
                    output.flush()
                    self.saved_count += 1
        except Exception as exc:
            self._error = exc
        finally:
            # release 封装 MP4 索引；正常停止和异常退出都必须关闭全部视频。
            for video_writer in video_writers.values():
                try:
                    video_writer.release()
                except Exception as exc:
                    if self._error is None:
                        self._error = exc


def read_sample(gripper, tactile, names):
    """读取同一采样时刻的夹爪位置和左右最新触觉帧。"""

    position = gripper.read()
    packets = {name: tactile.latest(name) for name in names}
    timestamp = time.perf_counter()
    for name, packet in packets.items():
        if packet is None or timestamp - packet.timestamp > 1.0:
            raise RuntimeError(f"{name} 触觉数据缺失或超过 1 秒未更新")
        if packet.deformation is None:
            raise RuntimeError(f"{name} defm 形变数据缺失")
    return timestamp, position, packets


def wait_ready(gripper, tactile, names, timeout_s):
    """双触觉和夹爪都就绪后才允许开始记录。"""

    deadline = time.perf_counter() + timeout_s
    while True:
        try:
            return read_sample(gripper, tactile, names)
        except RuntimeError as exc:
            if time.perf_counter() >= deadline:
                raise TimeoutError(f"等待采集数据就绪超时: {exc}") from exc
            time.sleep(0.05)


def collect_episode(args, gripper, tactile, names):
    """每段开始前复位，结束时排空写盘队列；返回是否退出程序。"""

    print("[采集] 复位双触觉，请保持触觉表面无接触...", flush=True)
    tactile.reset(timeout_s=args.wait_timeout)
    first_sample = wait_ready(gripper, tactile, names, args.wait_timeout)
    recorder = TactilePositionRecorder(args.output_dir, names, target_hz=args.target_hz)
    print(f"[采集] 开始保存: {recorder.episode_dir}", flush=True)
    quit_requested = False
    start = time.perf_counter()
    next_tick = start
    period = 1.0 / args.target_hz
    try:
        sample = first_sample
        while True:
            recorder.submit(*sample)
            next_tick += period
            # 单调时钟调度采样，defm MP4 写盘在后台线程中完成。
            while time.perf_counter() < next_tick:
                if args.duration > 0 and time.perf_counter() - start >= args.duration:
                    return False
                key = read_key(min(0.02, max(0.0, next_tick - time.perf_counter())))
                if key in ("enter", "e", "q"):
                    quit_requested = key in ("e", "q")
                    return quit_requested
                if not sys.stdin.isatty():
                    time.sleep(min(0.01, max(0.0, next_tick - time.perf_counter())))
            if args.duration > 0 and time.perf_counter() - start >= args.duration:
                break
            if time.perf_counter() - next_tick > period:
                next_tick = time.perf_counter()
            sample = read_sample(gripper, tactile, names)
    finally:
        recorder.stop()
        print(
            f"[采集] 已保存 {recorder.saved_count} 条位置，左右 defm MP4 各 {recorder.saved_count} 帧: {recorder.episode_dir}",
            flush=True,
        )
    return quit_requested


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="机械臂重力补偿、夹爪失能，仅记录夹爪位置和双触觉 defm MP4")
    parser.add_argument("--output-dir", type=Path, default=Path("./data/tactile_pos"))
    parser.add_argument("--can-name", default="can_left")
    parser.add_argument("--dev0", default="0", help="右触觉设备编号或序列号")
    parser.add_argument("--dev1", default="2", help="左触觉设备编号或序列号")
    parser.add_argument("--target-hz", type=float, default=90.0)
    parser.add_argument("--backend", default="cuda")
    parser.add_argument("--wait-timeout", type=float, default=30.0)
    parser.add_argument("--duration", type=float, default=0.0, help="自动采集秒数，0 表示按 Enter 开始/停止")
    parser.add_argument("--mock", action="store_true", help="离线模拟夹爪位置和双触觉")
    args = parser.parse_args(argv)
    if not math.isfinite(args.target_hz) or args.target_hz < 1:
        parser.error("--target-hz 必须是大于等于 1 的有限数值")
    if not math.isfinite(args.duration) or args.duration < 0:
        parser.error("--duration 必须是大于等于 0 的有限数值")
    if not math.isfinite(args.wait_timeout) or args.wait_timeout <= 0:
        parser.error("--wait-timeout 必须是大于 0 的有限数值")
    if args.duration == 0 and not sys.stdin.isatty():
        parser.error("非交互终端请使用 --duration 指定采集秒数")
    return args


def main(argv=None):
    args = parse_args(argv)
    config = TactileConfig(
        dev0=args.dev0,
        dev1=args.dev1,
        target_hz=args.target_hz,
        backend=args.backend,
        enable_deformation=True,
        enable_depth=False,
        enable_shear=False,
        enable_force=False,
    )
    names = (config.name0, config.name1)
    gripper = PassiveGripper(args.can_name, args.mock)
    tactile = build_tactile_source(config, args.mock)
    try:
        gripper.connect()
        tactile.start()
        wait_ready(gripper, tactile, names, args.wait_timeout)
        print(
            "[采集] 机械臂已开启重力补偿，夹爪失能；仅记录夹爪位置和触觉。Enter 开始/停止一段；e/q 退出；Ctrl+C 保存退出。",
            flush=True,
        )
        with raw_terminal():
            if args.duration > 0:
                collect_episode(args, gripper, tactile, names)
            else:
                while True:
                    gripper.release()
                    key = read_key(0.1)
                    if key in ("e", "q"):
                        break
                    if key == "enter":
                        if collect_episode(args, gripper, tactile, names):
                            break
                        print("[采集] Enter 再开始一段；e/q 退出。", flush=True)
        return 0
    except KeyboardInterrupt:
        print("\n[采集] 已停止并保存。", flush=True)
        return 0
    except Exception as exc:
        print(f"[采集] 失败: {exc}", file=sys.stderr, flush=True)
        return 1
    finally:
        try:
            gripper.close()
        finally:
            tactile.stop()


if __name__ == "__main__":
    sys.exit(main())
