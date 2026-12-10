#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Reusable tactile sensor reader.

Example:
    from tactile_sensor_reader import TactileSensorReader

    with TactileSensorReader(dev_id=0, target_hz=90, enable_force=True) as reader:
        frame = reader.read()
        print(frame.fid, frame.img.shape, frame.force)
"""

import time
import threading
from dataclasses import dataclass
from typing import Iterator, Optional, Tuple, Union

import numpy as np


Wrench6D = Tuple[float, float, float, float, float, float]


@dataclass(frozen=True)
class TactileFrame:
    fid: int
    timestamp: float
    img: np.ndarray
    actual_hz: float
    force: Optional[Wrench6D] = None
    raw: object = None
    raw_img: Optional[np.ndarray] = None
    infer: object = None
    infer_img: Optional[np.ndarray] = None
    deformation: Optional[np.ndarray] = None
    shear: Optional[np.ndarray] = None
    depth: Optional[np.ndarray] = None

    @property
    def fx(self) -> Optional[float]:
        return None if self.force is None else self.force[0]

    @property
    def fy(self) -> Optional[float]:
        return None if self.force is None else self.force[1]

    @property
    def fz(self) -> Optional[float]:
        return None if self.force is None else self.force[2]

    @property
    def mx(self) -> Optional[float]:
        return None if self.force is None else self.force[3]

    @property
    def my(self) -> Optional[float]:
        return None if self.force is None else self.force[4]

    @property
    def mz(self) -> Optional[float]:
        return None if self.force is None else self.force[5]


def parse_dev_id(value: Union[int, str]) -> Union[int, str]:
    if isinstance(value, int):
        return value
    try:
        return int(value)
    except ValueError:
        return value


def force_to_wrench(force_arr) -> Wrench6D:
    """Normalize getForce() output into (fx, fy, fz, mx, my, mz)."""
    if isinstance(force_arr, (tuple, list)) and len(force_arr) == 2:
        force_arr = force_arr[1]
    f = np.asarray(force_arr, dtype=np.float32).reshape(-1)
    if f.size < 6:
        raise ValueError(f"wrench size < 6, got shape={np.asarray(force_arr).shape}")
    return tuple(map(float, f[:6]))


def image_info(img: np.ndarray) -> str:
    arr = np.asarray(img)
    return (
        f"shape={arr.shape} dtype={arr.dtype} "
        f"min={arr.min()} max={arr.max()} mean={arr.mean():.2f}"
    )


class TactileSensorReader:
    """Read tactile images, optional flow/depth/shear, and optional 6D force."""

    def __init__(
        self,
        dev_id: Union[int, str] = 0,
        target_hz: float = 90.0,
        backend: str = "cuda",
        enable_raw: bool = True,
        enable_infer: bool = False,
        enable_deformation: bool = False,
        enable_depth: bool = False,
        enable_shear: bool = False,
        enable_force: bool = False,
        force_mode: str = "pipeline",
        show_fps: bool = False,
        remote_addr: str = "10.42.0.224:50052",
        pc_host: str = "10.42.0.1",
        pc_port: int = 60000,
        timeout_ms: int = 200,
        auto_connect: bool = True,
    ):
        self.dev_id = parse_dev_id(dev_id)
        self.target_hz = max(1.0, float(target_hz))
        self.backend = backend
        self.enable_raw = bool(enable_raw)
        self.enable_infer = bool(enable_infer)
        self.enable_deformation = bool(enable_deformation)
        self.enable_depth = bool(enable_depth)
        self.enable_shear = bool(enable_shear)
        self.enable_force = bool(enable_force)
        self.force_mode = str(force_mode).strip().lower()
        if self.force_mode not in {"pipeline", "process"}:
            raise ValueError("force_mode must be 'pipeline' or 'process'")
        if self.enable_force and self.force_mode == "process" and (
            self.enable_deformation or self.enable_depth or self.enable_shear
        ):
            raise ValueError(
                "force_mode='process' cannot be used together with real-time "
                "deformation/depth/shear. It can conflict with the SDK TensorRT "
                "background pipeline. Use force_mode='pipeline' for live streams."
            )
        self.show_fps = show_fps
        self.remote_addr = remote_addr
        self.pc_host = pc_host
        self.pc_port = pc_port
        self.timeout_ms = timeout_ms

        self.sensor = None
        self.last_fid = -1
        self.frame_count = 0
        self.rate_count = 0
        self.actual_hz = 0.0
        self.last_force: Optional[Wrench6D] = None
        self.last_timings = {}
        self._rate_t0 = time.perf_counter()
        self._next_tick = self._rate_t0

        if auto_connect:
            self.connect()

    def connect(self):
        if self.sensor is not None:
            return self

        from dmrobotics import Mode, Sensor, SensorOptions

        opt = SensorOptions(
            dev_id=self.dev_id,
            backend=self.backend,
            mode=Mode.STANDARD,
            show_fps=self.show_fps,
            max_fps=int(round(self.target_hz)),
            enable_raw=self.enable_raw,
            enable_deformation=self.enable_deformation or self.enable_force,
            enable_depth=self.enable_depth,
            enable_shear=self.enable_shear,
            enable_force=self.enable_force and self.force_mode == "pipeline",
            remote_addr=self.remote_addr,
            pc_host=self.pc_host,
            pc_port=self.pc_port,
        )
        self.sensor = Sensor(opt)
        self.sensor.setMaxFPS(int(round(self.target_hz)))
        return self

    def close(self):
        if self.sensor is not None:
            hardware = self.sensor.hardware
            # SDK 1.2.10 的 disconnect 会释放图像句柄，但没有等待后台读取结束。
            # 先停止 DMV1 的图像/形变线程，避免 release/read 并发及解释器退出竞态。
            if hasattr(hardware, "_DMV1__stop"):
                sdk_threads = [
                    thread for thread in threading.enumerate()
                    if thread is not threading.current_thread()
                    and getattr(getattr(thread, "_target", None), "__self__", None) is hardware
                ]
                hardware._DMV1__stop = True
                deadline = time.monotonic() + 3.0
                for thread in sdk_threads:
                    thread.join(timeout=max(0.0, deadline - time.monotonic()))
                if any(thread.is_alive() for thread in sdk_threads):
                    raise RuntimeError("触觉 SDK 后台线程未能停止，不能并发释放相机句柄")
            self.sensor.disconnect()
            self.sensor = None

    def __enter__(self):
        return self.connect()

    def __exit__(self, exc_type, exc, tb):
        self.close()

    def reset(self):
        self._require_sensor().reset()

    def set_enable_flags(
        self,
        raw: Optional[bool] = None,
        deformation: Optional[bool] = None,
        depth: Optional[bool] = None,
        shear: Optional[bool] = None,
    ):
        if raw is not None:
            self.enable_raw = bool(raw)
        if deformation is not None:
            self.enable_deformation = bool(deformation)
        if depth is not None:
            self.enable_depth = bool(depth)
        if shear is not None:
            self.enable_shear = bool(shear)

        sensor = self._require_sensor()
        sensor.setEnableFlags(
            raw=self.enable_raw,
            deformation=self.enable_deformation or self.enable_force,
            depth=self.enable_depth,
            shear=self.enable_shear,
        )

    def set_base_frame(self, frame: Optional[TactileFrame] = None):
        sensor = self._require_sensor()
        if frame is None:
            frame = self.read()
        sensor.setBaseFrame(frame.raw)

    def read(self) -> Optional[TactileFrame]:
        """Read one new frame. Returns None on timeout or invalid image."""
        sensor = self._require_sensor()
        timings = {}
        t_total = time.perf_counter()
        t0 = time.perf_counter()
        self._pace()
        timings["pace_ms"] = (time.perf_counter() - t0) * 1000.0

        t0 = time.perf_counter()
        if sensor.getDevStatus() != 0:
            time.sleep(0.005)
            self.last_timings = timings
            return None
        timings["status_ms"] = (time.perf_counter() - t0) * 1000.0

        t0 = time.perf_counter()
        if not sensor.wait_for_new(self.last_fid, timeout_ms=self.timeout_ms):
            timings["wait_ms"] = (time.perf_counter() - t0) * 1000.0
            self.last_timings = timings
            return None
        timings["wait_ms"] = (time.perf_counter() - t0) * 1000.0

        fid_for_frame = self.last_fid
        raw = None
        raw_img = None
        infer = None
        infer_img = None
        deformation = None
        shear = None
        depth = None

        if self.enable_infer:
            t0 = time.perf_counter()
            fid, infer = sensor.getInferImg()
            infer_img = getattr(infer, "img", None) if infer is not None else None
            if fid is not None:
                fid_for_frame = fid
            timings["infer_ms"] = (time.perf_counter() - t0) * 1000.0

        if self.enable_raw:
            t0 = time.perf_counter()
            fid, raw = sensor.getRawImg()
            raw_img = getattr(raw, "img", None) if raw is not None else None
            if fid is not None:
                fid_for_frame = fid
            timings["raw_ms"] = (time.perf_counter() - t0) * 1000.0

        if self.enable_deformation:
            t0 = time.perf_counter()
            fid, deformation = sensor.getDeformation2D()
            if fid is not None:
                fid_for_frame = fid
            timings["deformation_ms"] = (time.perf_counter() - t0) * 1000.0

        if self.enable_force and not (
            self.enable_raw
            or self.enable_infer
            or self.enable_deformation
            or self.enable_shear
            or self.enable_depth
        ):
            t0 = time.perf_counter()
            fid, deformation = sensor.getDeformation2D()
            if fid is not None:
                fid_for_frame = fid
            timings["deformation_ms"] = (time.perf_counter() - t0) * 1000.0

        if self.enable_shear:
            t0 = time.perf_counter()
            fid, shear = sensor.getShear()
            if fid is not None:
                fid_for_frame = fid
            timings["shear_ms"] = (time.perf_counter() - t0) * 1000.0

        if self.enable_depth:
            t0 = time.perf_counter()
            fid, depth = sensor.getDepth()
            if fid is not None:
                fid_for_frame = fid
            timings["depth_ms"] = (time.perf_counter() - t0) * 1000.0

        if fid_for_frame == self.last_fid:
            self.last_timings = timings
            return None
        self.last_fid = fid_for_frame

        img = raw_img if raw_img is not None else infer_img
        if img is None:
            self.last_timings = timings
            return None

        if self.enable_force and self.force_mode == "pipeline":
            t0 = time.perf_counter()
            self.last_force = force_to_wrench(sensor.getForce())
            timings["force_ms"] = (time.perf_counter() - t0) * 1000.0
        elif self.enable_force and self.force_mode == "process":
            if raw is None:
                raise RuntimeError("force_mode='process' requires enable_raw=True")
            t0 = time.perf_counter()
            _, _, _, _, force_arr, _ = sensor.process(raw, getforce=True)
            self.last_force = force_to_wrench(force_arr)
            timings["force_process_ms"] = (time.perf_counter() - t0) * 1000.0
        force = self.last_force if self.enable_force else None
        now = time.perf_counter()
        self._update_rate(now)
        timings["total_ms"] = (time.perf_counter() - t_total) * 1000.0
        self.last_timings = timings

        return TactileFrame(
            fid=fid_for_frame,
            timestamp=now,
            img=img,
            actual_hz=self.actual_hz,
            force=force,
            raw=raw,
            raw_img=raw_img,
            infer=infer,
            infer_img=infer_img,
            deformation=deformation,
            shear=shear,
            depth=depth,
        )

    def frames(self) -> Iterator[TactileFrame]:
        """Yield valid frames forever until the caller breaks."""
        while True:
            frame = self.read()
            if frame is not None:
                yield frame

    def _pace(self):
        now = time.perf_counter()
        sleep_s = self._next_tick - now
        if sleep_s > 0:
            time.sleep(sleep_s)
        self._next_tick += 1.0 / self.target_hz

    def _update_rate(self, now: float):
        self.frame_count += 1
        self.rate_count += 1
        if now - self._rate_t0 >= 1.0:
            self.actual_hz = self.rate_count / (now - self._rate_t0)
            self.rate_count = 0
            self._rate_t0 = now

    def _require_sensor(self):
        if self.sensor is None:
            self.connect()
        return self.sensor
