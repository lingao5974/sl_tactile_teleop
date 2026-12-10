#!/usr/bin/env python3

import csv
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from .camera import BaseCameraSource
from .config import AppConfig
from .robot import BaseRobot
from .tactile import BaseTactileSource, TactilePacket
from .timing import now_s


class RecordingError(RuntimeError):
    """写入线程中断，当前 episode 只包含中断前的数据。"""


class EpisodeRecorder:
    """负责 episode 目录创建、CSV、相机视频和触觉视频落盘。"""

    def __init__(self, config: AppConfig, robot: BaseRobot, camera: BaseCameraSource, tactile: BaseTactileSource):
        self.config = config
        self.robot = robot
        self.camera = camera
        self.tactile = tactile
        self.episode_dir: Path | None = None
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._recording = False
        self.error = None

    @property
    def recording(self) -> bool:
        return self._recording

    def prepare_episode(self) -> Path:
        """按当前时间创建 episode_* 目录。"""

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.episode_dir = self.config.output_dir / f"episode_{stamp}"
        (self.episode_dir / "videos").mkdir(parents=True, exist_ok=True)
        for name in (self.config.tactile.name0, self.config.tactile.name1):
            (self.episode_dir / "tactile_videos" / name).mkdir(parents=True, exist_ok=True)
        return self.episode_dir

    def start(self):
        """复位双触觉后，启动采集写入线程。"""

        if self.episode_dir is None:
            self.prepare_episode()
        self._stop.clear()
        self.error = None
        print("[采集] 开始前复位双触觉传感器...", flush=True)
        self.tactile.reset(timeout_s=10.0)
        self._wait_all_latest_data()
        self._recording = True
        record_thread = threading.Thread(target=self._run_recording, daemon=True)
        self._threads = [record_thread]
        record_thread.start()

    def stop(self):
        """停止写入并关闭所有文件。"""

        if not self._recording:
            return
        self._stop.set()
        for thread in self._threads:
            thread.join()
        self._threads = []
        self._recording = False
        if self.error is not None:
            raise RecordingError(f"录制中断 {self.episode_dir}: {self.error}") from self.error

    def _run_recording(self):
        try:
            self._record_loop()
        except Exception as exc:
            message = f"[采集] {self.episode_dir} 录制中断：{exc}"
            print(message, flush=True)
            self.error = exc
            self._stop.set()
            (self.episode_dir / "recording_error.txt").write_text(message + "\n", encoding="utf-8")

    def _record_loop(self):
        """按 90Hz 统一时间轴写入机器人、触觉、相机索引和视频。"""

        import cv2

        camera_video_writers = {}
        tactile_video_writers = {}
        try:
            self._write_episode(cv2, camera_video_writers, tactile_video_writers)
        finally:
            for writer in (*camera_video_writers.values(), *tactile_video_writers.values()):
                writer.release()

    def _write_episode(self, cv2, camera_video_writers, tactile_video_writers):
        tactile_names = (self.config.tactile.name0, self.config.tactile.name1)
        camera_names = ("camera_f", "camera_l")
        last_tactile_fids = {name: None for name in tactile_names}
        local_tactile_fids = {name: 0 for name in tactile_names}
        video_indices = {name: 0 for name in camera_names}
        self._prepare_video_writers(cv2, camera_names, tactile_names, camera_video_writers, tactile_video_writers)
        sample_index = 0
        robot_path = self.episode_dir / "robot.csv"
        tactile_path = self.episode_dir / "tactile_force.csv"
        sync_path = self.episode_dir / "sync_index.csv"
        with (
            robot_path.open("w", newline="", encoding="utf-8") as robot_f,
            tactile_path.open("w", newline="", encoding="utf-8") as tactile_f,
            sync_path.open("w", newline="", encoding="utf-8") as sync_f,
        ):
            robot_writer = csv.writer(robot_f)
            tactile_writer = csv.writer(tactile_f)
            sync_writer = csv.writer(sync_f)
            robot_writer.writerow(
                [
                    "sample_index",
                    "timestamp",
                    "joint_1",
                    "joint_2",
                    "joint_3",
                    "joint_4",
                    "joint_5",
                    "joint_6",
                    "gripper",
                ]
            )
            tactile_header = ["sample_index", "timestamp"]
            for name in tactile_names:
                tactile_header.extend(
                    [
                        f"{name}_fid",
                        f"{name}_sdk_fid",
                        f"{name}_fx",
                        f"{name}_fy",
                        f"{name}_fz",
                        f"{name}_mx",
                        f"{name}_my",
                        f"{name}_mz",
                    ]
                )
            tactile_writer.writerow(tactile_header)
            sync_writer.writerow(
                [
                    "sample_index",
                    "timestamp",
                    "camera_f_video_frame",
                    "camera_f_timestamp",
                    "camera_l_video_frame",
                    "camera_l_timestamp",
                    f"{self.config.tactile.name0}_fid",
                    f"{self.config.tactile.name1}_fid",
                ]
            )
            period_s = 1.0 / max(1.0, float(self.config.tactile.target_hz))
            next_sample_t = now_s()
            while True:
                # 停止时必须停在 3 行小组边界：相机行 + 两行触觉/关节行。
                # 如果已经写了相机行，就继续补齐后两行；如果正好在边界，就直接退出。
                if self._stop.is_set() and sample_index % 3 == 0:
                    break
                timestamp = now_s()
                if sample_index % 3 == 0:
                    frames = {name: self.camera.latest_fresh(name) for name in camera_names}
                    missing = [name for name, frame in frames.items() if frame is None]
                    if missing:
                        raise RecordingError(
                            f"{', '.join(missing)} 超过 {self.config.camera.max_frame_age_s:g} 秒没有新图像"
                        )
                state = self.robot.get_state()
                packets = {name: self.tactile.latest(name) for name in tactile_names}
                robot_writer.writerow(
                    [
                        sample_index,
                        f"{state.timestamp:.9f}",
                        *[f"{v:.9f}" for v in state.joints],
                        f"{state.gripper:.9f}",
                    ]
                )
                tactile_row = [sample_index, f"{timestamp:.9f}"]
                for name in tactile_names:
                    packet = packets[name]
                    if packet is not None and last_tactile_fids[name] != packet.fid:
                        # local fid 是 episode 内连续编号，从 1 开始；sdk_fid 保留原始 SDK 帧号用于排查掉帧。
                        local_tactile_fids[name] += 1
                        last_tactile_fids[name] = packet.fid
                    if packet is not None:
                        self._write_tactile_videos(cv2, tactile_video_writers, packet)
                    tactile_row.extend(self._force_cells(packet, local_tactile_fids[name]))
                tactile_writer.writerow(tactile_row)
                sync_row = [
                    sample_index,
                    f"{timestamp:.9f}",
                    "",
                    "",
                    "",
                    "",
                    self._local_packet_fid(
                        packets[self.config.tactile.name0], local_tactile_fids[self.config.tactile.name0]
                    ),
                    self._local_packet_fid(
                        packets[self.config.tactile.name1], local_tactile_fids[self.config.tactile.name1]
                    ),
                ]
                if sample_index % 3 == 0:
                    # 相机为 30Hz，因此每 3 个 90Hz sample 写 1 帧相机视频。
                    self._write_camera_samples(cv2, frames, camera_video_writers, video_indices, sync_row)
                sync_writer.writerow(sync_row)
                sample_index += 1
                next_sample_t += period_s
                sleep_s = next_sample_t - now_s()
                if sleep_s > 0:
                    time.sleep(sleep_s)
                elif now_s() - next_sample_t > period_s:
                    next_sample_t = now_s()

    def _prepare_video_writers(self, cv2, camera_names, tactile_names, camera_video_writers, tactile_video_writers):
        """正式写 CSV 前创建视频 writer，避免第 0 帧记录后被初始化阻塞。"""

        for name in camera_names:
            frame = self.camera.latest(name)
            if frame is not None:
                camera_video_writers[name] = self._make_video_writer(cv2, name, frame.image)
        for name in tactile_names:
            packet = self.tactile.latest(name)
            if packet is None:
                continue
            for image_type, frame in self._tactile_video_frames(cv2, packet).items():
                if frame is None:
                    continue
                tactile_video_writers[(name, image_type)] = self._make_tactile_video_writer(
                    cv2, name, image_type, frame
                )

    def _write_camera_samples(self, cv2, frames, video_writers, video_indices, sync_row):
        """每 3 个 90Hz 样本写入 1 次两路相机视频帧。"""

        for name, frame in frames.items():
            if name not in video_writers:
                video_writers[name] = self._make_video_writer(cv2, name, frame.image)
            video_writers[name].write(frame.image)
            if name == "camera_f":
                sync_row[2] = video_indices[name]
                sync_row[3] = f"{frame.timestamp:.9f}"
            else:
                sync_row[4] = video_indices[name]
                sync_row[5] = f"{frame.timestamp:.9f}"
            video_indices[name] += 1

    def _make_video_writer(self, cv2, name: str, image):
        height, width = image.shape[:2]
        fourcc = cv2.VideoWriter_fourcc(*self.config.camera.codec)
        return cv2.VideoWriter(
            str(self.episode_dir / "videos" / f"{name}.mp4"), fourcc, self.config.camera.video_hz, (width, height)
        )

    def _write_tactile_videos(self, cv2, tactile_video_writers: dict[tuple, object], packet: TactilePacket):
        """将触觉 raw/defm/depth/shear 写入 90Hz 视频。"""

        for image_type, frame in self._tactile_video_frames(cv2, packet).items():
            if frame is None:
                continue
            key = (packet.name, image_type)
            if key not in tactile_video_writers:
                tactile_video_writers[key] = self._make_tactile_video_writer(cv2, packet.name, image_type, frame)
            tactile_video_writers[key].write(frame)

    def _tactile_video_frames(self, cv2, packet: TactilePacket):
        """生成和 SDK demo 显示一致、可写入视频的触觉帧。"""

        images = {
            "raw": packet.image,
            "defm": self._flow_to_image(cv2, packet.deformation),
            "depth": self._depth_to_image(packet.depth),
            "shear": self._flow_to_image(cv2, packet.shear),
        }
        return {
            image_type: self._ensure_video_frame(cv2, image)
            for image_type, image in images.items()
            if image is not None
        }

    def _make_tactile_video_writer(self, cv2, name: str, image_type: str, image):
        height, width = image.shape[:2]
        fourcc = cv2.VideoWriter_fourcc(*self.config.camera.codec)
        path = self.episode_dir / "tactile_videos" / name / f"{image_type}.mp4"
        return cv2.VideoWriter(str(path), fourcc, self.config.tactile.target_hz, (width, height))

    def _ensure_video_frame(self, cv2, image):
        """OpenCV mp4 写入使用 3 通道 BGR 帧。"""

        arr = np.asarray(image)
        if arr.ndim == 2:
            return cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
        if arr.ndim == 3 and arr.shape[2] == 1:
            return cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
        if arr.ndim == 3 and arr.shape[2] == 3:
            return np.ascontiguousarray(arr)
        return None

    def _flow_to_image(self, cv2, flow):
        """按 SDK demo 的黑底箭头方式保存二维形变/剪切场。"""

        if flow is None:
            return None
        arr = np.asarray(flow)
        if arr.ndim < 3 or arr.shape[2] < 2:
            return self._depth_to_image(arr)
        canvas = np.zeros((*arr.shape[:2], 3), dtype=np.uint8)
        return self._put_arrows_on_image(canvas, arr, step=16, scale=20.0)

    def _depth_to_image(self, depth):
        """按 SDK demo 的 depth * 100 方式保存深度图。"""

        if depth is None:
            return None
        arr = np.asarray(depth)
        if arr.size == 0:
            return None
        return (arr * 100.0).clip(0, 255).astype(np.uint8)

    def _put_arrows_on_image(
        self,
        image: np.ndarray,
        flow_hw2: np.ndarray,
        *,
        step: int = 16,
        scale: float = 1.0,
        min_len: float = 0.5,
        tip_ratio: float = 0.30,
        tip_angle_deg: float = 25.0,
        color=(0, 255, 0),
        thickness: int = 1,
    ) -> np.ndarray:
        """本地复刻 SDK demo 使用的箭头绘制函数，避免录制时依赖 SDK utils。"""

        import cv2

        height, width = flow_hw2.shape[:2]
        img = image.copy()
        offset = step // 2
        ys = np.arange(offset, height, step, dtype=np.int32)
        xs = np.arange(offset, width, step, dtype=np.int32)
        if ys.size == 0 or xs.size == 0:
            return img
        grid_y, grid_x = np.meshgrid(ys, xs, indexing="ij")
        vectors = flow_hw2[grid_y, grid_x, :] * float(scale)
        lengths = np.linalg.norm(vectors, axis=2)
        mask = lengths > float(min_len)
        if not np.any(mask):
            return img
        grid_y, grid_x, vectors, lengths = grid_y[mask], grid_x[mask], vectors[mask], lengths[mask]
        p0 = np.stack([grid_x, grid_y], axis=1).astype(np.int32)
        p1 = (p0 + vectors).astype(np.int32)
        angle = np.deg2rad(tip_angle_deg)
        cos_v, sin_v = np.cos(angle), np.sin(angle)
        unit = vectors / (lengths[:, None] + 1e-6)
        vx, vy = unit[:, 0], unit[:, 1]
        rot1_x = cos_v * vx + sin_v * vy
        rot1_y = -sin_v * vx + cos_v * vy
        rot2_x = cos_v * vx - sin_v * vy
        rot2_y = sin_v * vx + cos_v * vy
        tip_len = lengths * tip_ratio
        q1 = np.zeros_like(p1)
        q1[:, 0] = p1[:, 0] - (rot1_x * tip_len).astype(np.int32)
        q1[:, 1] = p1[:, 1] - (rot1_y * tip_len).astype(np.int32)
        q2 = np.zeros_like(p1)
        q2[:, 0] = p1[:, 0] - (rot2_x * tip_len).astype(np.int32)
        q2[:, 1] = p1[:, 1] - (rot2_y * tip_len).astype(np.int32)
        lines = np.stack([p0, p1], axis=1)
        tips = np.concatenate([np.stack([p1, q1], axis=1), np.stack([p1, q2], axis=1)], axis=0)
        cv2.polylines(img, lines, False, color, thickness, cv2.LINE_AA)
        cv2.polylines(img, tips, False, color, thickness, cv2.LINE_AA)
        return img

    def _force_cells(self, packet: TactilePacket, local_fid: int):
        if packet is None:
            return ["", "", "", "", "", "", "", ""]
        if packet.force is None:
            return [local_fid, packet.fid, "", "", "", "", "", ""]
        return [local_fid, packet.fid, *[f"{float(v):.9f}" for v in packet.force[:6]]]

    def _local_packet_fid(self, packet: TactilePacket | None, local_fid: int):
        return "" if packet is None else local_fid

    def _wait_all_latest_data(self):
        """录制启动前等待两路相机和两路触觉都有最新数据。"""

        tactile_names = (self.config.tactile.name0, self.config.tactile.name1)
        camera_names = ("camera_f", "camera_l")
        started = now_s()
        deadline = started + 5.0
        while not self._stop.is_set():
            tactile_ready = all(self.tactile.latest(name) is not None for name in tactile_names)
            missing = []
            for name in camera_names:
                frame = self.camera.latest_fresh(name)
                if frame is None or frame.timestamp < started:
                    missing.append(name)
            if tactile_ready and not missing:
                return
            if now_s() >= deadline:
                raise TimeoutError(f"录制启动超时：{', '.join(missing) or '触觉'} 未在 5 秒内返回新数据")
            time.sleep(0.01)
