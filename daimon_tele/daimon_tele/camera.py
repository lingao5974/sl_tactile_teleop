#!/usr/bin/env python3

import os
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from xmlrpc.client import Error as XmlRpcError
from xmlrpc.client import ServerProxy, Transport

import numpy as np

from .config import CameraConfig
from .timing import now_s


@dataclass
class CameraFrame:
    """相机帧。"""

    name: str
    timestamp: float
    image: np.ndarray


class BaseCameraSource:
    """双相机数据源基类。"""

    def start(self):
        raise NotImplementedError

    def stop(self):
        raise NotImplementedError

    def latest(self, name: str) -> CameraFrame | None:
        raise NotImplementedError

    def latest_fresh(self, name: str) -> CameraFrame | None:
        frame = self.latest(name)
        if frame is not None and now_s() - frame.timestamp <= self.config.max_frame_age_s:
            return frame
        return None


class MockCameraSource(BaseCameraSource):
    """无 ROS 测试用双相机，生成彩色测试图。"""

    def __init__(self, config: CameraConfig):
        self.config = config
        self._frames: dict[str, CameraFrame] = {}
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)

    def latest(self, name: str) -> CameraFrame | None:
        return self._frames.get(name)

    def _loop(self):
        import cv2

        idx = 0
        period = 1.0 / self.config.video_hz
        while not self._stop.is_set():
            for name, color in (("camera_f", (40, 150, 240)), ("camera_l", (80, 220, 120))):
                img = np.zeros((480, 640, 3), dtype=np.uint8)
                img[:] = color
                cv2.putText(img, f"{name} {idx}", (40, 240), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 0), 3)
                self._frames[name] = CameraFrame(name, now_s(), img)
            idx += 1
            self._stop.wait(period)


class _CameraRpcTransport(Transport):
    def make_connection(self, host):
        connection = super().make_connection(host)
        connection.timeout = 1.0
        return connection


class UsbCameraSource(BaseCameraSource):
    """通过稳定的 USB 序列号路径直接读取双相机，无需 ROS。"""

    _STARTUP_ATTEMPTS = 3
    _WARMUP_FRAMES = 6

    def __init__(self, config: CameraConfig):
        self.config = config
        self._frames = {}
        self._threads = []
        self._errors = {}
        self._ready = {}
        self._usb_devices = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()

    def start(self):
        # V4L2 不支持 CAP_PROP_READ_TIMEOUT_MSEC，使用 OpenCV 的专用超时配置。
        os.environ.setdefault("OPENCV_VIDEOIO_V4L_SELECT_TIMEOUT", "2")
        devices = {"camera_f": self.config.device_f, "camera_l": self.config.device_l}
        if Path(devices["camera_f"]).resolve() == Path(devices["camera_l"]).resolve():
            raise ValueError("前、左相机不能使用同一个 USB 设备")
        self._stop.clear()
        self._errors.clear()
        self._ready = {name: threading.Event() for name in devices}
        try:
            for name, device in devices.items():
                if not Path(device).exists():
                    raise FileNotFoundError(f"{name} 未连接: {device}")
                if self.config.backend == "libuvc":
                    from .uvc_capture import usb_identity

                    self._usb_devices[device] = usb_identity(device)
            # 每路连续收到预热帧后再启动下一路和触觉，避免首帧假就绪。
            for name, device in devices.items():
                thread = threading.Thread(target=self._read_loop, args=(name, device), daemon=True)
                thread.start()
                self._threads.append(thread)
                while not self._ready[name].wait(0.05):
                    self._raise_if_failed()
                self._raise_if_failed()
        except BaseException:
            self.stop()
            raise

    def _open_capture(self, device):
        if self.config.backend == "libuvc":
            from .uvc_capture import LibuvcCapture

            return LibuvcCapture(self._usb_devices[device], self.config.width, self.config.height, self.config.video_hz)
        import cv2

        cap = cv2.VideoCapture(device, cv2.CAP_V4L2)
        try:
            if not cap.isOpened():
                raise RuntimeError(f"无法打开 USB 相机: {device}")
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.config.width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.config.height)
            cap.set(cv2.CAP_PROP_FPS, self.config.video_hz)
            # Dabai 单缓冲会降到约 20Hz，三缓冲由读取线程持续排空。
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 3)
            return cap
        except BaseException:
            cap.release()
            raise

    def _read_loop(self, name, device):
        for attempt in range(1, self._STARTUP_ATTEMPTS + 1):
            if self._stop.is_set():
                return
            cap = None
            failure = None
            try:
                cap = self._open_capture(device)
                frames_read = 0
                while not self._stop.is_set():
                    ok, image = cap.read()
                    if self._stop.is_set():
                        return
                    if not ok or image is None:
                        raise RuntimeError("USB 图像读取失败，请检查线缆、带宽和其他占用进程")
                    frames_read += 1
                    if frames_read < self._WARMUP_FRAMES:
                        continue
                    with self._lock:
                        self._frames[name] = CameraFrame(name, now_s(), image)
                    if not self._ready[name].is_set():
                        print(
                            f"[相机] {name} 已就绪（{self.config.backend}）: {device}，MJPG {self.config.width}×{self.config.height} @ {self.config.video_hz:g}Hz",
                            flush=True,
                        )
                        self._ready[name].set()
                return
            except Exception as exc:
                failure = exc
            finally:
                if cap is not None:
                    cap.release()
                with self._lock:
                    self._frames.pop(name, None)
            if self._stop.is_set():
                return
            # 只重试启动；运行中丢流必须上报，防止录制跨越中断。
            if self._ready[name].is_set() or attempt == self._STARTUP_ATTEMPTS:
                with self._lock:
                    self._errors[name] = failure
                return
            print(
                f"[相机] {name} 启动失败（{failure}），正在重新打开 {attempt + 1}/{self._STARTUP_ATTEMPTS}...",
                flush=True,
            )
            if self._stop.wait(0.3):
                return

    def _raise_if_failed(self):
        with self._lock:
            errors = dict(self._errors)
        if errors:
            detail = "; ".join(f"{name}: {error}" for name, error in errors.items())
            raise RuntimeError(f"相机采集失败: {detail}")

    def latest(self, name):
        self._raise_if_failed()
        with self._lock:
            return self._frames.get(name)

    def stop(self):
        self._stop.set()
        # V4L2 在设备掉线时可能等待内部超时；由读取线程释放句柄，避免并发 release/read。
        for thread in self._threads:
            thread.join(timeout=12.0)
        self._threads = []
        with self._lock:
            self._frames.clear()


class RosCameraSource(BaseCameraSource):
    """ROS 图像订阅器，订阅两路 sensor_msgs/Image。"""

    def __init__(self, config: CameraConfig):
        self.config = config
        self._frames: dict[str, CameraFrame] = {}
        self._lock = threading.RLock()
        self._subs = []
        self._stop = threading.Event()
        self._monitor = None
        self._bridge = None
        self._bridge_failed = False

    def start(self):
        add_ros_python_paths()
        print("[相机] 导入 rospy/cv_bridge/sensor_msgs...", flush=True)
        import rospy
        from cv_bridge import CvBridge
        from sensor_msgs.msg import Image

        if not rospy.core.is_initialized():
            print("[相机] 初始化 ROS 节点 daimon_tele_camera_subscriber...", flush=True)
            rospy.init_node("daimon_tele_camera_subscriber", anonymous=True, disable_signals=True)
        print(f"[相机] 订阅 {self.config.topic_f}", flush=True)
        print(f"[相机] 订阅 {self.config.topic_l}", flush=True)
        self._bridge = CvBridge()
        self._subs = [
            rospy.Subscriber(
                self.config.topic_f, Image, self._callback, callback_args="camera_f", queue_size=1, buff_size=2**22
            ),
            rospy.Subscriber(
                self.config.topic_l, Image, self._callback, callback_args="camera_l", queue_size=1, buff_size=2**22
            ),
        ]
        self._stop.clear()
        self._monitor = threading.Thread(target=self._monitor_subscriptions, daemon=True)
        self._monitor.start()
        print("[相机] 订阅创建完成。", flush=True)

    def stop(self):
        self._stop.set()
        if self._monitor is not None:
            self._monitor.join()
        for sub in self._subs:
            sub.unregister()
        self._subs = []
        with self._lock:
            self._frames.clear()

    def _monitor_subscriptions(self):
        # ROS1 master 重启会丢失旧进程的注册，即使 RViz 已经能收到新发布者的图像。
        import rosgraph
        import rospy

        caller, node_uri = rospy.get_name(), rospy.get_node_uri()
        with (
            ServerProxy(rosgraph.get_master_uri(), transport=_CameraRpcTransport()) as master,
            ServerProxy(node_uri, transport=_CameraRpcTransport()) as node,
        ):
            while not self._stop.wait(1.0) and not rospy.is_shutdown():
                for name, sub in zip(("camera_f", "camera_l"), self._subs, strict=False):
                    if self.latest_fresh(name) is not None:
                        continue
                    try:
                        code, _, publishers = master.registerSubscriber(
                            caller, sub.resolved_name, "sensor_msgs/Image", node_uri
                        )
                        if code == 1 and publishers:
                            node.publisherUpdate("/master", sub.resolved_name, publishers)
                    except (OSError, XmlRpcError) as exc:
                        rospy.logwarn_throttle(5, f"等待相机话题重新连接 {sub.resolved_name}: {exc}")

    def latest(self, name: str) -> CameraFrame | None:
        with self._lock:
            return self._frames.get(name)

    def _callback(self, msg, name: str):
        image = self._image_msg_to_bgr(msg)
        # 同步索引必须使用和触觉、机械臂一致的本机单调时间。
        # ROS header 时间可能是 epoch/仿真时间，不能直接和 SDK 触觉时间比较。
        ts = now_s()
        with self._lock:
            self._frames[name] = CameraFrame(name, ts, image)

    def _image_msg_to_bgr(self, msg):
        """优先使用 cv_bridge，失败时手动解析常见 Image 编码。"""

        if self._bridge is not None and not self._bridge_failed:
            try:
                return self._bridge.imgmsg_to_cv2(msg, desired_encoding="bgr8")
            except Exception as exc:
                self._bridge_failed = True
                print(f"[相机] cv_bridge 转换失败，切换为手动解析: {exc}", flush=True)
        return image_msg_to_bgr_numpy(msg)


def build_camera_source(config: CameraConfig, mock: bool) -> BaseCameraSource:
    """根据配置创建相机源。"""

    if mock:
        return MockCameraSource(config)
    if config.backend in ("usb", "libuvc"):
        return UsbCameraSource(config)
    if config.backend == "ros":
        return RosCameraSource(config)
    raise ValueError(f"未知相机后端: {config.backend}")


def add_ros_python_paths():
    """补充 ROS1 常见 Python 路径，兼容 conda 环境隔离。"""

    candidates = [
        "/usr/lib/python3/dist-packages",
        "/opt/ros/noetic/lib/python3/dist-packages",
        "/opt/ros/melodic/lib/python2.7/dist-packages",
    ]
    for path in candidates:
        if Path(path).exists() and path not in sys.path:
            sys.path.append(path)


def image_msg_to_bgr_numpy(msg):
    """不依赖 cv_bridge，将 sensor_msgs/Image 转为 OpenCV BGR 图像。"""

    encoding = (msg.encoding or "").lower()
    height = int(msg.height)
    width = int(msg.width)
    step = int(msg.step)

    if encoding in {"bgr8", "rgb8"}:
        image = image_msg_to_array(msg, np.uint8, 3, height, width, step)
        if encoding == "rgb8":
            image = image[:, :, ::-1]
        return np.ascontiguousarray(image)

    if encoding in {"mono8", "8uc1"}:
        gray = image_msg_to_array(msg, np.uint8, 1, height, width, step)
        return np.repeat(gray[:, :, None], 3, axis=2)

    if encoding in {"mono16", "16uc1"}:
        gray16 = image_msg_to_array(msg, np.uint16, 1, height, width, step)
        gray8 = np.clip(gray16 / 256, 0, 255).astype(np.uint8)
        return np.repeat(gray8[:, :, None], 3, axis=2)

    raise ValueError(f"暂不支持图像编码: {msg.encoding}")


def image_msg_to_array(msg, dtype, channels: int, height: int, width: int, step: int):
    """按 ROS Image 的 step 处理每行 padding。"""

    item_size = np.dtype(dtype).itemsize
    row_values = step // item_size
    data = np.frombuffer(msg.data, dtype=dtype)
    rows = data.reshape(height, row_values)
    useful_values = width * channels
    rows = rows[:, :useful_values]
    if channels == 1:
        return rows.reshape(height, width)
    return rows.reshape(height, width, channels)
