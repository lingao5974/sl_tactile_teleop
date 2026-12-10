"""验证 USB 启动超时重试与运行中断不会造成假就绪。"""

import threading
import time
from unittest.mock import patch

import numpy as np
import pytest

from daimon_tele.camera import UsbCameraSource
from daimon_tele.config import CameraConfig


class FakeCapture:
    def __init__(self, good_frames=None):
        self.good_frames = good_frames
        self.frames = 0
        self.released = False
        self.fail = threading.Event()

    def read(self):
        time.sleep(0.002)
        if self.fail.is_set() or (self.good_frames is not None and self.frames >= self.good_frames):
            return False, None
        self.frames += 1
        return True, np.zeros((2, 2, 3), np.uint8)

    def release(self):
        self.released = True


def test_reopens_camera_that_stalls_after_first_frame():
    source = UsbCameraSource(CameraConfig())
    stalled, front, left = FakeCapture(1), FakeCapture(), FakeCapture()
    with (
        patch("daimon_tele.camera.Path.exists", return_value=True),
        patch.object(source, "_open_capture", side_effect=[stalled, front, left]) as opening,
    ):
        try:
            source.start()
            assert stalled.released
            assert opening.call_count == 3
            assert source.latest_fresh("camera_f") is not None
            assert source.latest_fresh("camera_l") is not None
        finally:
            source.stop()
    assert front.released and left.released


def test_startup_failure_is_bounded_and_releases_every_capture():
    source = UsbCameraSource(CameraConfig())
    failed = [FakeCapture(0) for _ in range(3)]
    with (
        patch("daimon_tele.camera.Path.exists", return_value=True),
        patch.object(source, "_open_capture", side_effect=failed) as opening,
    ):
        with pytest.raises(RuntimeError, match="camera_f.*USB 图像读取失败"):
            source.start()
    assert opening.call_count == 3
    assert all(cap.released for cap in failed)
    assert not source._frames
    assert not source._threads


def test_running_dropout_propagates_without_reconnect_or_stale_frame():
    source = UsbCameraSource(CameraConfig())
    front, left = FakeCapture(), FakeCapture()
    with (
        patch("daimon_tele.camera.Path.exists", return_value=True),
        patch.object(source, "_open_capture", side_effect=[front, left]) as opening,
    ):
        try:
            source.start()
            front.fail.set()
            deadline = time.monotonic() + 1
            while time.monotonic() < deadline:
                try:
                    source.latest_fresh("camera_f")
                except RuntimeError as exc:
                    assert "camera_f" in str(exc)
                    break
                time.sleep(0.005)
            else:
                pytest.fail("读取线程退出后没有向调用者报告错误")
            assert opening.call_count == 2
            assert "camera_f" not in source._frames
        finally:
            source.stop()
