"""触觉子进程失败应中止等待，不能继续返回旧帧。"""

import queue
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from daimon_tele.config import TactileConfig
from daimon_tele.tactile import DualTactileSource, add_sdk_path


def test_dead_worker_does_not_return_cached_packet():
    source = DualTactileSource(TactileConfig())
    source._last_packets["sensor_right"] = object()
    source._procs = [SimpleNamespace(name="sensor_right", exitcode=1)]
    with pytest.raises(RuntimeError, match="sensor_right.*退出"):
        source.latest("sensor_right")


def test_sdk_failure_reaches_parent_before_worker_cleanup_finishes():
    source = DualTactileSource(TactileConfig())
    source._procs = [SimpleNamespace(name="sensor_left", exitcode=None)]
    source._status_queue = queue.Queue()
    collector = threading.Thread(target=source._collect_loop)
    collector.start()
    try:
        source._status_queue.put(
            {"type": "fatal", "name": "sensor_left", "message": "cudaGetDeviceCount failed with error code 804"}
        )
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline:
            try:
                source.latest("sensor_left")
            except RuntimeError as exc:
                assert "sensor_left" in str(exc) and "804" in str(exc)
                break
            time.sleep(0.005)
        else:
            pytest.fail("未将 SDK 初始化错误传递给调用者")
    finally:
        source._collector_stop.set()
        collector.join(timeout=1)


def test_sdk_reader_stops_image_thread_before_releasing_capture():
    add_sdk_path()
    from tactile_sensor_reader import TactileSensorReader

    class Hardware:
        _DMV1__stop = False

        def update_image(self):
            while not self._DMV1__stop:
                time.sleep(0.001)

    hardware = Hardware()
    worker = threading.Thread(target=hardware.update_image)
    worker.start()
    reader = TactileSensorReader(auto_connect=False)

    def disconnect():
        assert not worker.is_alive(), "后台读取结束前不能释放相机"

    sensor = SimpleNamespace(hardware=hardware, disconnect=Mock(side_effect=disconnect))
    reader.sensor = sensor
    try:
        reader.close()
        reader.close()
        sensor.disconnect.assert_called_once()
        assert reader.sensor is None
    finally:
        hardware._DMV1__stop = True
        worker.join(timeout=1)


def test_abnormal_worker_exit_is_not_reported_as_success():
    source = DualTactileSource(TactileConfig())
    source._procs = [SimpleNamespace(name="sensor_right", exitcode=-6, join=Mock(), is_alive=lambda: False)]
    with pytest.raises(RuntimeError, match="sensor_right.*-6"):
        source.stop()
