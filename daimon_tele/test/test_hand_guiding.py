"""手推示教与录制按键流程的离线验证。"""

import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

from daimon_tele import teleop_collect


class HandGuidingTests(unittest.TestCase):
    def test_waiting_for_input_enables_gravity_without_recording_or_homing(self):
        robot, recorder = Mock(), Mock()
        recorder.recording = False

        def read_key(_):
            robot.set_gravity_compensation.assert_called_once_with(True)
            robot.move_home.assert_not_called()
            recorder.start.assert_not_called()
            recorder.prepare_episode.assert_not_called()
            return "e"

        with (
            patch.object(teleop_collect, "raw_terminal", return_value=nullcontext()),
            patch.object(teleop_collect, "read_key", side_effect=read_key),
        ):
            self.assertEqual(teleop_collect.run_keyboard_loop(robot, recorder, 1), 0)

    def test_s_then_enter_keeps_existing_home_and_record_flow(self):
        events = []
        robot, recorder = Mock(), Mock()
        recorder.recording = False
        robot.set_gravity_compensation.side_effect = lambda value: events.append(("gravity", value))
        robot.move_home.side_effect = lambda: events.append(("home",))

        def start():
            recorder.recording = True
            events.append(("record",))

        recorder.start.side_effect = start
        with (
            patch.object(teleop_collect, "raw_terminal", return_value=nullcontext()),
            patch.object(teleop_collect, "read_key", side_effect=["s", "enter", "e"]),
            patch.object(teleop_collect, "wait_all_sensors_ready", return_value=True),
        ):
            self.assertEqual(teleop_collect.run_keyboard_loop(robot, recorder, 1), 0)
        self.assertEqual(events, [("gravity", True), ("gravity", False), ("home",), ("gravity", True), ("record",)])
        recorder.stop.assert_called_once()

    def test_gravity_start_failure_does_not_enter_keyboard_loop(self):
        robot, recorder = Mock(), Mock()
        robot.set_gravity_compensation.side_effect = RuntimeError("模型不可用")
        with patch.object(teleop_collect, "read_key") as read_key:
            with self.assertRaisesRegex(RuntimeError, "模型不可用"):
                teleop_collect.run_keyboard_loop(robot, recorder, 1)
        read_key.assert_not_called()
        recorder.start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
