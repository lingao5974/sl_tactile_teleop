"""验证 libuvc 句柄释放、真实 JPEG 解码与超时处理。"""

import ctypes as ct
from unittest.mock import patch

import cv2
import numpy as np
import pytest

from daimon_tele.uvc_capture import LibuvcCapture, UsbIdentity, _FrameHeader


class FakeUvc:
    def __init__(self, fail_start=False):
        self.closed = []
        self.fail_start = fail_start
        self.timeout = False
        image = np.full((48, 64, 3), (25, 90, 150), dtype=np.uint8)
        ok, jpeg = cv2.imencode(".jpg", image)
        assert ok
        self.buffer = ct.create_string_buffer(jpeg.tobytes())
        self.frame = _FrameHeader(ct.addressof(self.buffer), jpeg.size, 64, 48, 7)

    @staticmethod
    def allocate(out, value):
        ct.cast(out, ct.POINTER(ct.c_void_p))[0] = value
        return 0

    def uvc_init(self, out, _):
        return self.allocate(out, 1)

    def uvc_find_device(self, ctx, out, vendor, product, serial):
        assert (vendor, product, serial) == (0x2BC5, 0x0557, b"front-serial")
        return self.allocate(out, 2)

    def uvc_open(self, device, out):
        return self.allocate(out, 3)

    def uvc_get_stream_ctrl_format_size(self, handle, control, format, width, height, fps):
        assert (format, width, height, fps) == (7, 64, 48, 30)
        return 0

    def uvc_stream_open_ctrl(self, handle, out, control):
        return self.allocate(out, 4)

    def uvc_stream_start(self, *args):
        return -6 if self.fail_start else 0

    def uvc_stream_get_frame(self, handle, out, timeout):
        if self.timeout:
            return -7
        ct.cast(out, ct.POINTER(ct.POINTER(_FrameHeader)))[0] = ct.pointer(self.frame)
        return 0

    def uvc_strerror(self, code):
        return b"busy"

    def uvc_stream_close(self, handle):
        self.closed.append("stream")

    def uvc_close(self, handle):
        self.closed.append("handle")

    def uvc_unref_device(self, handle):
        self.closed.append("device")

    def uvc_exit(self, handle):
        self.closed.append("context")


def capture(lib):
    with patch("daimon_tele.uvc_capture._load_library", return_value=lib):
        return LibuvcCapture(UsbIdentity(0x2BC5, 0x0557, "front-serial"), 64, 48, 30)


def test_jpeg_decodes_to_owned_bgr_image_and_release_is_idempotent():
    lib = FakeUvc()
    source = capture(lib)
    try:
        ok, image = source.read()
        assert ok and image.shape == (48, 64, 3)
        assert np.allclose(image[0, 0], (25, 90, 150), atol=3)
        ct.memset(lib.buffer, 0, len(lib.buffer))
        assert np.allclose(image[0, 0], (25, 90, 150), atol=3)
    finally:
        source.release()
        source.release()
    assert lib.closed == ["stream", "handle", "device", "context"]


def test_start_failure_releases_partial_native_resources():
    lib = FakeUvc(fail_start=True)
    with pytest.raises(RuntimeError, match="front-serial.*启动视频流.*busy"):
        capture(lib)
    assert lib.closed == ["stream", "handle", "device", "context"]


def test_timeout_returns_no_cached_frame():
    lib = FakeUvc()
    source = capture(lib)
    try:
        assert source.read()[0]
        lib.timeout = True
        assert source.read() == (False, None)
    finally:
        source.release()


def test_bad_payload_is_rejected_before_decoding():
    lib = FakeUvc()
    source = capture(lib)
    try:
        lib.frame.data_bytes = 1 << 40
        with pytest.raises(RuntimeError, match="无效 MJPEG"):
            source.read()
    finally:
        source.release()
