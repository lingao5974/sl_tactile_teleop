"""通过 libuvc 直接读取 MJPEG，绕开部分 Dabai 的 V4L2 首帧停流问题。"""

import ctypes as ct
from ctypes.util import find_library
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class UsbIdentity:
    vendor: int
    product: int
    serial: str


def usb_identity(device: str) -> UsbIdentity:
    """在 libuvc 接管接口前，从当前视频节点解析真实 USB 序列号。"""
    node = Path(device).resolve(strict=True).name
    interface = (Path("/sys/class/video4linux") / node / "device").resolve(strict=True)
    for parent in interface.parents:
        if (parent / "idVendor").is_file() and (parent / "idProduct").is_file():
            serial_file = parent / "serial"
            serial = serial_file.read_text().strip() if serial_file.is_file() else ""
            if not serial:
                raise RuntimeError(f"USB 相机缺少序列号，无法确保左右映射: {device}")
            return UsbIdentity(
                int((parent / "idVendor").read_text(), 16), int((parent / "idProduct").read_text(), 16), serial
            )
    raise RuntimeError(f"找不到视频节点对应的 USB 设备: {device}")


class _StreamControl(ct.Structure):
    # 对应 libuvc 0.0.7 的 uvc_stream_ctrl_t，使用本机 ABI 对齐。
    _fields_ = [
        ("bmHint", ct.c_uint16),
        ("bFormatIndex", ct.c_uint8),
        ("bFrameIndex", ct.c_uint8),
        ("dwFrameInterval", ct.c_uint32),
        ("wKeyFrameRate", ct.c_uint16),
        ("wPFrameRate", ct.c_uint16),
        ("wCompQuality", ct.c_uint16),
        ("wCompWindowSize", ct.c_uint16),
        ("wDelay", ct.c_uint16),
        ("dwMaxVideoFrameSize", ct.c_uint32),
        ("dwMaxPayloadTransferSize", ct.c_uint32),
        ("dwClockFrequency", ct.c_uint32),
        ("bmFramingInfo", ct.c_uint8),
        ("bPreferredVersion", ct.c_uint8),
        ("bMinVersion", ct.c_uint8),
        ("bMaxVersion", ct.c_uint8),
        ("bInterfaceNumber", ct.c_uint8),
    ]


class _FrameHeader(ct.Structure):
    # 仅访问 uvc_frame_t 的稳定前缀，内存由 libuvc 分配和管理。
    _fields_ = [
        ("data", ct.c_void_p),
        ("data_bytes", ct.c_size_t),
        ("width", ct.c_uint32),
        ("height", ct.c_uint32),
        ("frame_format", ct.c_int),
    ]


def _load_library():
    path = find_library("uvc")
    if not path:
        raise RuntimeError("未找到 libuvc，请安装 libuvc 0.0.7 或使用 --camera-backend usb")
    lib = ct.CDLL(path)
    pointer = ct.c_void_p
    signatures = {
        "uvc_init": ([ct.POINTER(pointer), pointer], ct.c_int),
        "uvc_find_device": ([pointer, ct.POINTER(pointer), ct.c_int, ct.c_int, ct.c_char_p], ct.c_int),
        "uvc_open": ([pointer, ct.POINTER(pointer)], ct.c_int),
        "uvc_get_stream_ctrl_format_size": (
            [pointer, ct.POINTER(_StreamControl), ct.c_int, ct.c_int, ct.c_int, ct.c_int],
            ct.c_int,
        ),
        "uvc_stream_open_ctrl": ([pointer, ct.POINTER(pointer), ct.POINTER(_StreamControl)], ct.c_int),
        "uvc_stream_start": ([pointer, pointer, pointer, ct.c_uint8], ct.c_int),
        "uvc_stream_get_frame": ([pointer, ct.POINTER(ct.POINTER(_FrameHeader)), ct.c_int32], ct.c_int),
        "uvc_stream_close": ([pointer], None),
        "uvc_close": ([pointer], None),
        "uvc_unref_device": ([pointer], None),
        "uvc_exit": ([pointer], None),
        "uvc_strerror": ([ct.c_int], ct.c_char_p),
    }
    for name, (args, result) in signatures.items():
        function = getattr(lib, name)
        function.argtypes, function.restype = args, result
    return lib


class LibuvcCapture:
    """与读取线程配合的同步采集句柄，read/release 由同一线程调用。"""

    def __init__(self, identity: UsbIdentity, width: int, height: int, fps: float):
        if int(fps) != fps or fps <= 0:
            raise ValueError("libuvc 帧率必须为正整数")
        self._lib = _load_library()
        self._context, self._device = ct.c_void_p(), ct.c_void_p()
        self._handle, self._stream = ct.c_void_p(), ct.c_void_p()
        self._shape = (height, width, 3)
        self._serial = identity.serial
        control = _StreamControl()
        try:
            self._check(self._lib.uvc_init(ct.byref(self._context), None), "初始化")
            self._check(
                self._lib.uvc_find_device(
                    self._context, ct.byref(self._device), identity.vendor, identity.product, identity.serial.encode()
                ),
                "查找设备",
            )
            self._check(self._lib.uvc_open(self._device, ct.byref(self._handle)), "打开设备")
            self._check(
                self._lib.uvc_get_stream_ctrl_format_size(self._handle, ct.byref(control), 7, width, height, int(fps)),
                "选择 MJPEG 模式",
            )
            self._check(
                self._lib.uvc_stream_open_ctrl(self._handle, ct.byref(self._stream), ct.byref(control)), "创建视频流"
            )
            self._check(self._lib.uvc_stream_start(self._stream, None, None, 0), "启动视频流")
        except BaseException:
            self.release()
            raise

    def _check(self, code, operation):
        if code < 0:
            message = self._lib.uvc_strerror(code).decode(errors="replace")
            raise RuntimeError(f"libuvc {self._serial} {operation}失败: {message} ({code})")

    def read(self):
        import cv2

        frame = ct.POINTER(_FrameHeader)()
        result = self._lib.uvc_stream_get_frame(self._stream, ct.byref(frame), 2_000_000)
        if result == -7:  # UVC_ERROR_TIMEOUT
            return False, None
        self._check(result, "读取图像")
        if not frame:
            return False, None
        header = frame.contents
        if not header.data or not 0 < header.data_bytes <= 16 * 1024 * 1024 or header.frame_format != 7:
            raise RuntimeError(f"libuvc {self._serial} 返回无效 MJPEG 帧")
        # 先复制库内缓冲，再解码；下一次取帧可能覆盖库内数据。
        jpeg = np.frombuffer(ct.string_at(header.data, header.data_bytes), dtype=np.uint8)
        image = cv2.imdecode(jpeg, cv2.IMREAD_COLOR)
        if image is None or image.shape != self._shape:
            raise RuntimeError(f"libuvc {self._serial} 图像解码或尺寸错误")
        return True, image

    def release(self):
        for field, close in (
            ("_stream", self._lib.uvc_stream_close),
            ("_handle", self._lib.uvc_close),
            ("_device", self._lib.uvc_unref_device),
            ("_context", self._lib.uvc_exit),
        ):
            handle = getattr(self, field)
            if handle:
                close(handle)
                setattr(self, field, ct.c_void_p())
