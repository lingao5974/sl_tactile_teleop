"""验证启动失败不会使能机械臂，并且释放已创建的数据源。"""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from daimon_tele import teleop_collect
from daimon_tele.config import AppConfig


class StartupTests(unittest.TestCase):
    def test_check_only_disables_auto_enable(self):
        with patch("sys.argv", ["teleop_collect", "--check-only", "--camera-backend", "usb"]):
            config = teleop_collect.build_config(teleop_collect.parse_args())
        self.assertFalse(config.robot.enable_on_connect)
        self.assertEqual(config.camera.backend, "usb")

    def test_check_only_does_not_enter_motion_or_recording(self):
        robot, camera, tactile, recorder = Mock(), Mock(), Mock(), Mock()
        robot.piper = None
        args = SimpleNamespace(check_only=True, duration=1, sensor_wait_timeout=0.1)
        with (
            patch.object(teleop_collect, "parse_args", return_value=args),
            patch.object(teleop_collect, "build_config", return_value=AppConfig(mock=True)),
            patch.object(teleop_collect, "build_robot", return_value=robot),
            patch.object(teleop_collect, "build_camera_source", return_value=camera),
            patch.object(teleop_collect, "build_tactile_source", return_value=tactile),
            patch.object(teleop_collect, "EpisodeRecorder", return_value=recorder),
            patch.object(teleop_collect, "wait_all_sensors_ready", return_value=True),
            patch.object(teleop_collect, "run_auto_episode") as auto,
            patch.object(teleop_collect, "run_keyboard_loop") as keyboard,
        ):
            self.assertEqual(teleop_collect.main(), 0)
        auto.assert_not_called()
        keyboard.assert_not_called()
        recorder.start.assert_not_called()
        robot.move_home.assert_not_called()
        robot.set_gravity_compensation.assert_not_called()
        robot.get_state.assert_called_once()
        camera.stop.assert_called_once()
        tactile.stop.assert_called_once()

    def test_preflight_failure_does_not_create_robot(self):
        with (
            patch.object(teleop_collect, "parse_args"),
            patch.object(teleop_collect, "build_config", return_value=AppConfig()),
            patch.object(teleop_collect, "check_startup", side_effect=RuntimeError("模型缺失")),
            patch.object(teleop_collect, "build_robot") as build_robot,
        ):
            self.assertEqual(teleop_collect.main(), 1)
            build_robot.assert_not_called()

    def run_failed_start(self, fail_camera):
        robot, camera, tactile, recorder = Mock(), Mock(), Mock(), Mock()
        robot.piper = None
        if fail_camera:
            camera.start.side_effect = RuntimeError("相机启动失败")
        args = SimpleNamespace(duration=0, sensor_wait_timeout=0.1)
        with (
            patch.object(teleop_collect, "parse_args", return_value=args),
            patch.object(teleop_collect, "build_config", return_value=AppConfig(mock=True)),
            patch.object(teleop_collect, "build_robot", return_value=robot),
            patch.object(teleop_collect, "build_camera_source", return_value=camera),
            patch.object(teleop_collect, "build_tactile_source", return_value=tactile),
            patch.object(teleop_collect, "EpisodeRecorder", return_value=recorder),
            patch.object(teleop_collect, "wait_all_sensors_ready", return_value=False),
        ):
            self.assertEqual(teleop_collect.main(), 1 if fail_camera else 2)
        robot.connect.assert_not_called()
        robot.close.assert_called_once()
        camera.stop.assert_called_once()
        tactile.stop.assert_called_once()
        recorder.stop.assert_called_once()

    def test_camera_failure_cleans_up_without_enabling_robot(self):
        self.run_failed_start(fail_camera=True)

    def test_sensor_timeout_cleans_up_without_enabling_robot(self):
        self.run_failed_start(fail_camera=False)


if __name__ == "__main__":
    unittest.main()
