"""使用真实 V3 编码器和内存发送端验证协议，不打开 CAN 或驱动硬件。"""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from can import Message

from daimon_tele.config import RobotConfig
from daimon_tele.robot import PiperRobot, RobotState
from piper_sdk import C_PiperInterface_V3


class PiperV3ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.frames = []
        self.robot = PiperRobot(RobotConfig(control_hz=1))
        # can_auto_init=False 保证 SDK 构造时也不会创建 socket。
        self.sdk = C_PiperInterface_V3(self.id(), can_auto_init=False)
        self.sdk._arm_can = SimpleNamespace(
            CAN_STATUS=SimpleNamespace(SEND_MESSAGE_SUCCESS=1),
            SendCanMessage=self.capture,
        )
        self.robot.piper = self.sdk

    def capture(self, ident, data):
        self.frames.append((ident, bytes(data)))
        return 1

    def assert_mit_frames(self):
        self.assertEqual(self.frames[0], (0x151, bytes.fromhex("01 06 00 ad 00 00 00 00")))
        joints = [(ident, data) for ident, data in self.frames if 0x15A <= ident <= 0x15F]
        self.assertEqual([ident for ident, _ in joints], list(range(0x15A, 0x160)))
        return [data for _, data in joints]

    @staticmethod
    def torque_code(data):
        return ((data[6] & 0x0F) << 8) | data[7]

    def test_homing_uses_v3_mode_and_12_bit_zero_torque(self):
        self.robot._send_mit_position([0.1] * 6 + [0.03])
        for data in self.assert_mit_frames():
            self.assertEqual(self.torque_code(data), 2047)
        # 夹爪仍使用宽度模式：0.03m = 30000 * 0.001mm。
        self.assertEqual(self.frames[-1], (0x159, bytes.fromhex("00 00 75 30 00 64 01 00")))

    def test_gravity_clamps_to_v3_range_and_releases_gripper(self):
        self.robot.config.gravity_torque_limit = 18.0  # 旧配置也不能超出 V3 编码范围。
        self.robot._ratio = np.ones(6)

        def gravity(*args):
            self.robot._gravity_stop.set()  # 只运行一轮，不创建后台线程。
            return np.array([100, -100, 8, -8, 0, 0])

        self.robot._pin = SimpleNamespace(gravity_compensation=gravity)
        with patch("daimon_tele.robot.Rate"):
            self.robot._gravity_loop()
        frames = self.assert_mit_frames()
        self.assertEqual([self.torque_code(data) for data in frames], [4095, 0, 3071, 1023, 2047, 2047])
        for data in frames:
            self.assertEqual(((data[3] & 0x0F) << 8) | data[4], 0)  # Kp = 0，允许手推。
        self.assertEqual(self.frames[-1], (0x159, bytes(8)))

    def test_exit_hold_also_uses_v3(self):
        self.robot.get_state = Mock(return_value=RobotState(0, [0.1] * 6, 0.03))
        with patch("daimon_tele.robot.Rate"):
            self.robot._hold_current_position(1)
        for data in self.assert_mit_frames():
            self.assertEqual(self.torque_code(data), 2047)

    def test_gravity_preserves_compensation_across_firmware_scaling(self):
        def gravity(*args):
            self.robot._gravity_stop.set()
            return np.ones(6)

        self.robot._pin = SimpleNamespace(gravity_compensation=gravity)
        with patch("daimon_tele.robot.Rate"):
            self.robot._gravity_loop()
        frames = self.assert_mit_frames()
        decoded = np.array([self.torque_code(data) * 32 / 4095 - 16 for data in frames])
        # 旧固件的 raw torque * b，与新固件 raw torque 的物理作用等价。
        old_raw = np.array([0.25, 0.25, 0.3, 1.25, 2.2, 1.25])
        np.testing.assert_allclose(decoded, old_raw * [4, 4, 4, 1, 1, 1], atol=32 / 4095)

    def test_v3_feedback_decodes_mode_joints_and_width(self):
        packets = {
            0x2A1: "01 00 06 00 00 00 00 00",
            0x2A5: "00 01 5f 90 ff fe a0 70",  # +90deg / -90deg
            0x2A6: "00 00 00 00 00 00 00 00",
            0x2A7: "00 00 00 00 00 00 00 00",
            0x2A8: "00 00 75 30 00 00 40 00",  # 30mm，宽度模式
        }
        for ident, data in packets.items():
            self.sdk.ParseCANFrame(Message(arbitration_id=ident, data=bytes.fromhex(data), is_extended_id=False))
        state = self.robot.get_state()
        np.testing.assert_allclose(state.joints[:2], [np.pi / 2, -np.pi / 2], atol=1e-7)
        self.assertAlmostEqual(state.gripper, 0.03)
        self.assertEqual(int(self.sdk.GetArmStatus().arm_status.mode_feed), 0x06)
        self.assertEqual(self.frames, [])


class FirmwareGuardTests(unittest.TestCase):
    def connect_with(self, firmware, enable=True):
        robot = PiperRobot(RobotConfig(enable_on_connect=enable))
        sdk = Mock()
        sdk.GetPiperFirmwareVersion.return_value = firmware
        sdk.EnablePiper.return_value = True
        return robot, sdk

    def test_v191_is_checked_before_enabling(self):
        robot, sdk = self.connect_with("S-V1.9-1")
        events = []
        sdk.GetPiperFirmwareVersion.side_effect = lambda: events.append("firmware") or "S-V1.9-1"
        sdk.EnablePiper.side_effect = lambda: events.append("enable") or True
        with patch("piper_sdk.C_PiperInterface_V3", return_value=sdk), patch("daimon_tele.robot.time.sleep"):
            robot.connect()
        self.assertEqual(events, ["firmware", "enable"])

    def test_old_firmware_never_enables(self):
        robot, sdk = self.connect_with("S-V1.8-2")
        with patch("piper_sdk.C_PiperInterface_V3", return_value=sdk):
            with self.assertRaisesRegex(RuntimeError, "旧 MIT 协议"):
                robot.connect()
        sdk.EnablePiper.assert_not_called()
        sdk.MotionCtrl_2.assert_not_called()

    def test_missing_firmware_never_enables(self):
        robot, sdk = self.connect_with(-0x4AF)
        with (
            patch("piper_sdk.C_PiperInterface_V3", return_value=sdk),
            patch("daimon_tele.robot.time.perf_counter", side_effect=[0, 0.1, 4]),
            patch("daimon_tele.robot.time.sleep"),
        ):
            with self.assertRaisesRegex(TimeoutError, "固件版本超时"):
                robot.connect()
        sdk.EnablePiper.assert_not_called()

    def test_read_only_connection_never_enables(self):
        robot, sdk = self.connect_with("S-V1.9-1", enable=False)
        with patch("piper_sdk.C_PiperInterface_V3", return_value=sdk), patch("daimon_tele.robot.time.sleep"):
            robot.connect()
        sdk.EnablePiper.assert_not_called()
        sdk.MotionCtrl_2.assert_not_called()


if __name__ == "__main__":
    unittest.main()
