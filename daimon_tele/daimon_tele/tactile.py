#!/usr/bin/env python3

import multiprocessing as mp
import queue
import signal
import sys
import threading
import time
from dataclasses import dataclass
from multiprocessing import shared_memory
from pathlib import Path

import numpy as np

from .config import TactileConfig
from .timing import Rate, now_s

IMAGE_LAYOUTS = {
    "raw": {"max_shape": (480, 640, 3), "dtype": np.uint8},
    "deformation": {"max_shape": (288, 384, 2), "dtype": np.float32},
    "depth": {"max_shape": (288, 384), "dtype": np.float32},
    "shear": {"max_shape": (288, 384, 2), "dtype": np.float32},
}
IMAGE_ORDER = ("raw", "deformation", "depth", "shear")
DTYPE_TO_CODE = {np.dtype(np.uint8): 1, np.dtype(np.float32): 2, np.dtype(np.float64): 3}
CODE_TO_DTYPE = {value: key for key, value in DTYPE_TO_CODE.items()}
# 每个触觉进程写一个共享内存环形缓冲区。recorder 读取最新完整帧；
# ring buffer 主要用于跨进程无锁传输和吸收短时调度抖动。
RING_SIZE = 64
# meta[0] 表示是否已有数据，meta[1] 表示下一个写入序号。
GLOBAL_META_SIZE = 8
# 每个 slot 保存一帧触觉的 fid/timestamp/force，以及 4 路图像的形状和 dtype。
SLOT_META_SIZE = 80
IMAGE_META_BASE = 16
IMAGE_META_STRIDE = 8


@dataclass
class TactilePacket:
    """触觉帧、力和同步信息。"""

    name: str
    fid: int
    timestamp: float
    image: np.ndarray | None
    force: tuple | None
    actual_hz: float
    deformation: np.ndarray | None = None
    depth: np.ndarray | None = None
    shear: np.ndarray | None = None


class BaseTactileSource:
    """双触觉数据源基类。"""

    def start(self):
        raise NotImplementedError

    def reset(self, timeout_s: float = 10.0):
        """复位双触觉，并等待复位后的新数据就绪。"""

        raise NotImplementedError

    def stop(self):
        raise NotImplementedError

    def latest(self, name: str) -> TactilePacket | None:
        raise NotImplementedError


class MockTactileSource(BaseTactileSource):
    """无硬件测试用触觉源，生成 90Hz 图片与 6 维力。"""

    def __init__(self, config: TactileConfig):
        self.config = config
        self._latest: dict[str, TactilePacket] = {}
        self._stop = threading.Event()
        self._threads = []

    def start(self):
        for name in (self.config.name0, self.config.name1):
            thread = threading.Thread(target=self._loop, args=(name,), daemon=True)
            thread.start()
            self._threads.append(thread)

    def reset(self, timeout_s: float = 10.0):
        """模拟源无需硬件复位。"""

        return

    def stop(self):
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout=1.0)

    def latest(self, name: str) -> TactilePacket | None:
        return self._latest.get(name)

    def _loop(self, name: str):
        import cv2

        fid = 0
        rate = Rate(self.config.target_hz)
        while not self._stop.is_set():
            img = np.zeros((240, 320, 3), dtype=np.uint8)
            base = 80 if name.endswith("0") else 130
            img[:] = (base, 60, 220 - base)
            cv2.putText(img, f"{name} {fid}", (20, 120), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
            t = now_s()
            force = tuple(float(np.sin(t + i)) for i in range(6))
            yy, xx = np.mgrid[0:120, 0:160]
            deformation = np.zeros((120, 160, 2), dtype=np.float32)
            deformation[..., 0] = np.sin((xx + fid) / 20.0)
            deformation[..., 1] = np.cos((yy + fid) / 20.0)
            depth = ((xx + yy + fid) % 255).astype(np.uint8)
            shear = np.zeros((120, 160, 2), dtype=np.float32)
            shear[..., 0] = np.cos((xx + fid) / 18.0)
            shear[..., 1] = np.sin((yy + fid) / 18.0)
            self._latest[name] = TactilePacket(
                name,
                fid,
                t,
                img,
                force if self.config.enable_force else None,
                self.config.target_hz,
                deformation=deformation if self.config.enable_deformation else None,
                depth=depth if self.config.enable_depth else None,
                shear=shear if self.config.enable_shear else None,
            )
            fid += 1
            rate.sleep()


class DualTactileSource(BaseTactileSource):
    """真实双触觉传感器读取器，每个传感器使用一个独立进程。"""

    def __init__(self, config: TactileConfig):
        self.config = config
        self._stop = None
        self._status_queue = None
        self._procs = []
        self._collector_stop = threading.Event()
        self._collector = None
        self._buffers = {}
        self._read_seq = {}
        self._last_packets = {}
        self._reset_controls = {}
        self._reset_lock = threading.Lock()
        self._fatal_errors = {}

    def start(self):
        self._fatal_errors.clear()
        try:
            mp.set_start_method("spawn", force=True)
        except RuntimeError:
            pass
        self._stop = mp.Event()
        self._status_queue = mp.Queue(maxsize=32)
        for desc in self._descs():
            buffer = create_shared_tactile_buffer(desc["name"])
            reset_control = create_tactile_reset_control()
            self._buffers[desc["name"]] = buffer
            self._reset_controls[desc["name"]] = reset_control
            print(
                f"[触觉] 启动进程 {desc['name']}: dev={desc['dev_id']} "
                f"remote={desc['remote']} pc={self.config.pc_host}:{desc['port']} "
                f"hz={self.config.target_hz} backend={self.config.backend}",
                flush=True,
            )
            proc = mp.Process(
                target=tactile_worker,
                args=(self.config, desc, buffer_worker_spec(buffer), reset_control, self._status_queue, self._stop),
                name=desc["name"],
            )
            proc.start()
            self._procs.append(proc)
        self._collector_stop.clear()
        self._collector = threading.Thread(target=self._collect_loop, daemon=True)
        self._collector.start()

    def reset(self, timeout_s: float = 10.0):
        """同时复位双触觉，并等待每个传感器产出复位后的第一帧。"""

        with self._reset_lock:
            names = (self.config.name0, self.config.name1)
            process_by_name = {proc.name: proc for proc in self._procs}
            unavailable = [
                name
                for name in names
                if name not in self._reset_controls
                or name not in process_by_name
                or not process_by_name[name].is_alive()
            ]
            if unavailable:
                raise RuntimeError(f"触觉进程未运行，无法复位: {', '.join(unavailable)}")

            request_ids = {}
            for name in names:
                control = self._reset_controls[name]
                control["done"].clear()
                control["result"].value = 0
                request_id = int(control["requested"].value) + 1
                request_ids[name] = request_id
                # 丢弃复位前的主进程缓存；read_seq 从当前写入位置继续，
                # 确保 reset() 返回后 latest() 只会拿到复位后的帧。
                buffer = self._buffers[name]
                self._read_seq[name] = int(buffer["meta"][1])
                self._last_packets.pop(name, None)
                control["requested"].value = request_id

            print("[触觉] 已请求双传感器复位，请保持传感器表面无接触...", flush=True)
            deadline = time.monotonic() + max(0.1, float(timeout_s))
            pending = set(names)
            failed = []
            while pending:
                for name in tuple(pending):
                    control = self._reset_controls[name]
                    if int(control["completed"].value) != request_ids[name]:
                        continue
                    pending.remove(name)
                    if int(control["result"].value) != 1:
                        failed.append(name)
                if not pending:
                    break

                stopped = [name for name in pending if not process_by_name[name].is_alive()]
                if stopped:
                    failed.extend(stopped)
                    pending.difference_update(stopped)
                    continue

                remaining_s = deadline - time.monotonic()
                if remaining_s <= 0:
                    break
                wait_name = next(iter(pending))
                self._reset_controls[wait_name]["done"].wait(min(0.05, remaining_s))

            if pending:
                detail = ", ".join(sorted(pending))
                if failed:
                    detail = f"{detail}；复位失败: {', '.join(sorted(set(failed)))}"
                raise TimeoutError(f"等待触觉复位完成超时: {detail}")
            if failed:
                raise RuntimeError(f"触觉复位失败: {', '.join(sorted(set(failed)))}")
            print("[触觉] 双传感器复位完成，复位后新帧已就绪。", flush=True)

    def stop(self):
        print("[触觉] 正在停止触觉进程...", flush=True)
        self._collector_stop.set()
        if self._stop is not None:
            self._stop.set()
        failed = []
        for proc in self._procs:
            # 包含 SDK 后台图像/形变线程的退出等待。
            proc.join(timeout=5.0)
            if proc.is_alive():
                proc.terminate()
                proc.join(timeout=1.0)
            if proc.exitcode != 0:
                failed.append(f"{proc.name}（退出码 {proc.exitcode}）")
        if self._collector is not None:
            self._collector.join(timeout=1.0)
        if self._status_queue is not None:
            try:
                self._status_queue.close()
                self._status_queue.cancel_join_thread()
            except Exception:
                pass
        for buffer in self._buffers.values():
            close_shared_tactile_buffer(buffer)
        self._buffers = {}
        self._reset_controls = {}
        print("[触觉] 触觉进程已停止。", flush=True)
        if failed:
            raise RuntimeError(f"触觉进程未正常退出: {', '.join(failed)}")

    def latest(self, name: str) -> TactilePacket | None:
        # 失败进程不会再产生数据，不能继续等待或复用它最后一帧。
        if name in self._fatal_errors:
            raise RuntimeError(f"触觉 {name} 采集失败: {self._fatal_errors[name]}")
        for proc in self._procs:
            if proc.name == name and proc.exitcode is not None:
                raise RuntimeError(f"触觉 {name} 进程已退出（退出码 {proc.exitcode}），请检查上方 SDK 日志")
        buffer = self._buffers.get(name)
        if buffer is None:
            return None
        packet, next_seq = read_latest_shared_tactile_packet(name, buffer, self._read_seq.get(name))
        if packet is not None:
            self._read_seq[name] = next_seq
            self._last_packets[name] = packet
            return packet
        # recorder 固定 90Hz 采样；如果这一拍没有新触觉帧，就复用上一帧，
        # 保证 CSV 和触觉视频仍按 sample_index 对齐。
        return self._last_packets.get(name)

    def _collect_loop(self):
        while not self._collector_stop.is_set():
            try:
                packet = self._status_queue.get(timeout=0.1)
            except queue.Empty:
                continue
            if packet.get("type") == "status":
                print(f"[触觉] {packet['name']}: {packet['message']}", flush=True)
            elif packet.get("type") in ("error", "fatal"):
                if packet["type"] == "fatal":
                    self._fatal_errors[packet["name"]] = packet["message"]
                print(f"[触觉] {packet['name']} 异常: {packet['message']}", flush=True)

    def _descs(self):
        return [
            {
                "name": self.config.name0,
                "dev_id": self.config.dev0,
                "remote": self.config.remote0,
                "port": self.config.port0,
            },
            {
                "name": self.config.name1,
                "dev_id": self.config.dev1,
                "remote": self.config.remote1,
                "port": self.config.port1,
            },
        ]


def build_tactile_source(config: TactileConfig, mock: bool) -> BaseTactileSource:
    """根据配置创建触觉源。"""

    return MockTactileSource(config) if mock else DualTactileSource(config)


def tactile_worker(
    config: TactileConfig,
    desc: dict,
    buffer_spec: dict,
    reset_control: dict,
    status_queue: mp.Queue,
    stop_event: mp.Event,
):
    """单个触觉传感器进程。"""

    # 终端 Ctrl+C 会发给整个进程组；由父进程设置 stop_event 统一收尾。
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    reader = None
    buffer = None
    handled_reset_id = 0
    pending_reset_id = None
    try:
        add_sdk_path()
        buffer = open_shared_tactile_buffer(buffer_spec)
        put_status(status_queue, {"type": "status", "name": desc["name"], "message": "导入 tactile_sensor_reader"})
        from tactile_sensor_reader import TactileSensorReader

        put_status(status_queue, {"type": "status", "name": desc["name"], "message": "正在连接传感器"})
        reader = TactileSensorReader(
            dev_id=desc["dev_id"],
            target_hz=config.target_hz,
            backend=config.backend,
            enable_raw=True,
            enable_infer=False,
            enable_deformation=config.enable_deformation,
            enable_depth=config.enable_depth,
            enable_shear=config.enable_shear,
            enable_force=config.enable_force,
            force_mode=config.force_mode,
            remote_addr=desc["remote"],
            pc_host=config.pc_host,
            pc_port=desc["port"],
        )
        put_status(status_queue, {"type": "status", "name": desc["name"], "message": "连接完成，开始读取"})
        while not stop_event.is_set():
            requested_reset_id = int(reset_control["requested"].value)
            if requested_reset_id > handled_reset_id:
                handled_reset_id = requested_reset_id
                pending_reset_id = None
                put_status(
                    status_queue,
                    {"type": "status", "name": desc["name"], "message": "正在复位，请保持传感器表面无接触"},
                )
                try:
                    reader.reset()
                    pending_reset_id = requested_reset_id
                except Exception as exc:
                    put_status(
                        status_queue,
                        {"type": "error", "name": desc["name"], "message": f"复位失败: {exc!r}"},
                    )
                    complete_tactile_reset(reset_control, requested_reset_id, success=False)
                continue
            frame = reader.read()
            if frame is None:
                continue
            write_shared_tactile_packet(buffer, frame)
            if pending_reset_id is not None:
                put_status(
                    status_queue,
                    {"type": "status", "name": desc["name"], "message": "复位完成，已收到复位后新帧"},
                )
                complete_tactile_reset(reset_control, pending_reset_id, success=True)
                pending_reset_id = None
    except Exception as exc:
        put_status(status_queue, {"type": "fatal", "name": desc["name"], "message": repr(exc)})
        requested_reset_id = int(reset_control["requested"].value)
        if requested_reset_id > int(reset_control["completed"].value):
            complete_tactile_reset(reset_control, requested_reset_id, success=False)
    finally:
        if reader is not None:
            reader.close()
            put_status(status_queue, {"type": "status", "name": desc["name"], "message": "已关闭"})
        if buffer is not None:
            close_worker_shared_tactile_buffer(buffer)


def add_sdk_path():
    root = Path(__file__).resolve().parents[2] / "SDK_Publish_1.2.10"
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
        print(f"[触觉] 已加入 SDK 路径: {root}", flush=True)


def create_tactile_reset_control() -> dict:
    """创建父进程与单个触觉 worker 之间的复位同步状态。"""

    return {
        "requested": mp.Value("L", 0),
        "completed": mp.Value("L", 0),
        "result": mp.Value("i", 0),
        "done": mp.Event(),
    }


def complete_tactile_reset(control: dict, request_id: int, success: bool):
    """worker 发布某次复位的最终结果。"""

    control["result"].value = 1 if success else -1
    control["completed"].value = request_id
    control["done"].set()


def create_shared_tactile_buffer(name: str) -> dict:
    """为单个触觉传感器创建共享内存块。"""

    images = {}
    for image_name, layout in IMAGE_LAYOUTS.items():
        slot_size = int(np.prod(layout["max_shape"]) * np.dtype(layout["dtype"]).itemsize)
        size = slot_size * RING_SIZE
        shm = shared_memory.SharedMemory(create=True, size=size)
        images[image_name] = {"shm": shm, "slot_size": slot_size, "size": size}
    return {
        "name": name,
        "meta": mp.Array("d", GLOBAL_META_SIZE + SLOT_META_SIZE * RING_SIZE, lock=False),
        "images": images,
    }


def buffer_worker_spec(buffer: dict) -> dict:
    """提取可传给 spawn 子进程的共享内存描述。"""

    return {
        "meta": buffer["meta"],
        "images": {
            name: {"name": item["shm"].name, "slot_size": item["slot_size"], "size": item["size"]}
            for name, item in buffer["images"].items()
        },
    }


def open_shared_tactile_buffer(spec: dict) -> dict:
    """worker 进程打开父进程创建的共享内存。"""

    images = {}
    for name, item in spec["images"].items():
        images[name] = {
            "shm": shared_memory.SharedMemory(name=item["name"]),
            "slot_size": item["slot_size"],
            "size": item["size"],
        }
    return {"meta": spec["meta"], "images": images}


def close_shared_tactile_buffer(buffer: dict):
    """父进程关闭并释放共享内存。"""

    for item in buffer["images"].values():
        try:
            item["shm"].close()
        except Exception:
            pass
        try:
            item["shm"].unlink()
        except FileNotFoundError:
            pass
        except Exception:
            pass


def close_worker_shared_tactile_buffer(buffer: dict):
    """worker 进程只关闭共享内存句柄，不 unlink。"""

    for item in buffer["images"].values():
        try:
            item["shm"].close()
        except Exception:
            pass


def write_shared_tactile_packet(buffer: dict, frame):
    """worker 将最新触觉帧写入共享内存 ring buffer。"""

    meta = buffer["meta"]
    write_seq = int(meta[1])
    slot = write_seq % RING_SIZE
    slot_base = slot_meta_base(slot)
    slot_seq = write_seq + 1
    # slot seqlock：奇数表示这个 slot 正在写，偶数表示写完可读。
    meta[slot_base + 1] = slot_seq * 2 + 1
    meta[slot_base + 2] = int(frame.fid)
    meta[slot_base + 3] = float(frame.timestamp)
    meta[slot_base + 4] = float(frame.actual_hz)
    force = frame.force
    meta[slot_base + 5] = 1 if force is not None else 0
    for idx in range(6):
        meta[slot_base + 6 + idx] = float(force[idx]) if force is not None and idx < len(force) else 0.0
    write_shared_image(buffer, slot, "raw", frame.raw_img)
    write_shared_image(buffer, slot, "deformation", frame.deformation)
    write_shared_image(buffer, slot, "depth", frame.depth)
    write_shared_image(buffer, slot, "shear", frame.shear)
    meta[slot_base] = 1
    meta[slot_base + 1] = slot_seq * 2
    meta[0] = 1
    meta[1] = slot_seq


def write_shared_image(buffer: dict, slot: int, image_name: str, image):
    """写入单个图像数组及元数据。"""

    slot_index = IMAGE_ORDER.index(image_name)
    base = slot_meta_base(slot) + IMAGE_META_BASE + slot_index * IMAGE_META_STRIDE
    meta = buffer["meta"]
    if image is None:
        meta[base] = 0
        return
    arr = np.ascontiguousarray(image)
    dtype = np.dtype(arr.dtype)
    if dtype not in DTYPE_TO_CODE:
        arr = arr.astype(np.float32, copy=False)
        dtype = np.dtype(arr.dtype)
    item = buffer["images"][image_name]
    if arr.nbytes > item["slot_size"]:
        raise ValueError(
            f"{image_name} 共享内存槽不足: need={arr.nbytes} max={item['slot_size']} shape={arr.shape} dtype={arr.dtype}"
        )
    offset = slot * item["slot_size"]
    shm_arr = np.ndarray((arr.nbytes,), dtype=np.uint8, buffer=item["shm"].buf, offset=offset)
    shm_arr[: arr.nbytes] = arr.view(np.uint8).reshape(-1)
    meta[base] = 1
    meta[base + 1] = DTYPE_TO_CODE[dtype]
    meta[base + 2] = arr.ndim
    shape = list(arr.shape) + [1, 1, 1]
    meta[base + 3] = shape[0]
    meta[base + 4] = shape[1]
    meta[base + 5] = shape[2]
    meta[base + 6] = arr.nbytes


def read_latest_shared_tactile_packet(name: str, buffer: dict, read_seq: int | None):
    """主进程读取最新已完成帧，丢弃积压旧帧以避免实时采集延迟。"""

    meta = buffer["meta"]
    write_seq = int(meta[1])
    if int(meta[0]) != 1 or write_seq <= 0:
        return None, read_seq
    latest_read_seq = write_seq - 1
    if read_seq is not None and read_seq >= write_seq:
        return None, read_seq
    packet = read_shared_tactile_packet_at(name, buffer, latest_read_seq)
    if packet is None:
        return None, read_seq
    return packet, write_seq


def read_shared_tactile_packet_at(name: str, buffer: dict, read_seq: int) -> TactilePacket | None:
    """读取指定序号的 ring slot。"""

    meta = buffer["meta"]
    slot = read_seq % RING_SIZE
    slot_base = slot_meta_base(slot)
    expected_slot_seq = read_seq + 1
    for _ in range(3):
        seq_before = int(meta[slot_base + 1])
        # 如果 worker 正在写这个 slot，或者 slot 已被更新成别的序号，本次读取失败。
        if int(meta[slot_base]) != 1 or seq_before % 2 == 1 or seq_before != expected_slot_seq * 2:
            return None
        fid = int(meta[slot_base + 2])
        timestamp = float(meta[slot_base + 3])
        actual_hz = float(meta[slot_base + 4])
        force = tuple(float(meta[slot_base + 6 + idx]) for idx in range(6)) if int(meta[slot_base + 5]) == 1 else None
        raw = read_shared_image(buffer, slot, "raw")
        deformation = read_shared_image(buffer, slot, "deformation")
        depth = read_shared_image(buffer, slot, "depth")
        shear = read_shared_image(buffer, slot, "shear")
        seq_after = int(meta[slot_base + 1])
        if seq_before == seq_after and seq_after == expected_slot_seq * 2:
            return TactilePacket(
                name, fid, timestamp, raw, force, actual_hz, deformation=deformation, depth=depth, shear=shear
            )
    return None


def read_shared_image(buffer: dict, slot: int, image_name: str):
    """主进程复制单个共享内存图像。"""

    slot_index = IMAGE_ORDER.index(image_name)
    base = slot_meta_base(slot) + IMAGE_META_BASE + slot_index * IMAGE_META_STRIDE
    meta = buffer["meta"]
    if int(meta[base]) != 1:
        return None
    dtype = CODE_TO_DTYPE.get(int(meta[base + 1]))
    if dtype is None:
        return None
    ndim = int(meta[base + 2])
    shape = tuple(int(meta[base + 3 + idx]) for idx in range(ndim))
    nbytes = int(meta[base + 6])
    item = buffer["images"][image_name]
    if nbytes <= 0 or nbytes > item["slot_size"]:
        return None
    offset = slot * item["slot_size"]
    arr = np.ndarray((nbytes,), dtype=np.uint8, buffer=item["shm"].buf, offset=offset)[:nbytes].copy()
    return arr.view(dtype).reshape(shape).copy()


def slot_meta_base(slot: int) -> int:
    return GLOBAL_META_SIZE + slot * SLOT_META_SIZE


def put_status(out_queue: mp.Queue, item: dict):
    """状态队列只传小消息；满了就丢弃，绝不传图片大数组。"""

    try:
        out_queue.put_nowait(item)
        return
    except queue.Full:
        return
