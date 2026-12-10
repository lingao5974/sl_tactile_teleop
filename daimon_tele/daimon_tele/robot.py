#!/usr/bin/env python3

import math
import re
import sys
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .config import RobotConfig
from .timing import Rate, now_s


@dataclass
class RobotState:
    """机械臂与夹爪状态。"""

    timestamp: float
    joints: list[float]
    gripper: float


class BaseRobot:
    """机械臂控制基类，真实硬件和 mock 共用同一组方法。"""

    def connect(self):
        raise NotImplementedError

    def close(self):
        raise NotImplementedError

    def get_state(self) -> RobotState:
        raise NotImplementedError

    def set_gravity_compensation(self, enabled: bool):
        raise NotImplementedError

    def move_home(self):
        raise NotImplementedError


class MockRobot(BaseRobot):
    """无硬件测试用机械臂，模拟 7 维状态。"""

    def __init__(self, config: RobotConfig):
        self.config = config
        self.position = np.zeros(7, dtype=np.float64)
        self.gravity_enabled = False

    def connect(self):
        return self

    def close(self):
        self.gravity_enabled = False

    def get_state(self) -> RobotState:
        t = now_s()
        if self.gravity_enabled:
            self.position[:6] = 0.2 * np.sin(t + np.arange(6) * 0.3)
            self.position[6] = 0.02 + 0.01 * math.sin(t)
        return RobotState(t, self.position[:6].astype(float).tolist(), float(self.position[6]))

    def set_gravity_compensation(self, enabled: bool):
        self.gravity_enabled = bool(enabled)

    def move_home(self):
        target = np.asarray(self.config.initial_position, dtype=np.float64)
        start = self.position.copy()
        max_delta = float(np.max(np.abs(target - start)))
        steps = max(1, int(math.ceil(max_delta / 0.005)))
        rate = Rate(self.config.state_hz)
        for i in range(1, steps + 1):
            alpha = i / steps
            self.position = start + (target - start) * alpha
            rate.sleep()


class PiperRobot(BaseRobot):
    """真实松灵 Piper 机械臂控制器。"""

    RAD_TO_SDK_JOINT = 57295.7795
    M_TO_SDK_GRIPPER = 1000 * 1000
    # 固件 S-V1.8-8 起使用 V3 MIT 协议，包括本机 S-V1.9-1。
    MIT_MOVE_MODE = 0x06
    MIT_TORQUE_LIMIT = 16.0

    def __init__(self, config: RobotConfig):
        self.config = config
        self.piper = None
        self._lock = threading.RLock()
        self._gravity_thread = None
        self._gravity_stop = threading.Event()
        self._pin = None
        self._ratio = np.asarray(self.config.gravity_ratio, dtype=np.float64)

    def connect(self):
        self._add_local_sdk_paths()
        print(f"[机械臂] 导入 piper_sdk，CAN={self.config.can_name}", flush=True)
        try:
            from piper_sdk import C_PiperInterface_V3
        except ImportError as exc:
            raise RuntimeError(
                "S-V1.9-1 需要 piper_sdk V3 接口，请在当前环境安装 "
                "piper-sdk==0.7.0a1；并检查项目内是否有旧 SDK 覆盖安装版本。"
            ) from exc

        print("[机械臂] 创建 C_PiperInterface_V3...", flush=True)
        self.piper = C_PiperInterface_V3(self.config.can_name)
        print("[机械臂] ConnectPort...", flush=True)
        self.piper.ConnectPort()
        # ConnectPort 只启动接收和参数查询；验证协议后才允许使能。
        self._check_firmware()
        time.sleep(0.1)
        print(f"[机械臂] 当前使能状态: {self._safe_enable_status()}", flush=True)
        if not self.config.enable_on_connect:
            print("[机械臂] 跳过 EnablePiper，仅用于读取反馈。", flush=True)
            return self
        print("[机械臂] 等待 EnablePiper 成功...", flush=True)
        start_t = time.perf_counter()
        last_hint_t = start_t
        while not self.piper.EnablePiper():
            now = time.perf_counter()
            if now - last_hint_t >= 1.0:
                print(
                    f"[机械臂] 仍在等待 EnablePiper，已等待 {now - start_t:.1f}s，"
                    f"当前使能状态: {self._safe_enable_status()}",
                    flush=True,
                )
                last_hint_t = now
            if now - start_t > self.config.enable_timeout_s:
                raise TimeoutError(
                    f"EnablePiper 超时，请检查 CAN 名称 {self.config.can_name}、can_activate、机械臂上电和急停状态"
                )
            time.sleep(0.01)
        print("[机械臂] EnablePiper 成功。", flush=True)
        return self

    def _check_firmware(self):
        deadline = time.perf_counter() + 3.0
        while time.perf_counter() < deadline:
            version = self.piper.GetPiperFirmwareVersion()
            match = re.fullmatch(r"S-V(\d+)\.(\d+)-(\d+)", str(version))
            if match:
                numbers = tuple(int(part) for part in match.groups())
                if numbers < (1, 8, 8):
                    raise RuntimeError(
                        f"机械臂固件 {version} 使用旧 MIT 协议，当前 V3 适配需要 S-V1.8-8 或更新固件；未发送使能指令。"
                    )
                print(f"[机械臂] 固件 {version}，使用 V3 MIT 协议（模式 0x06、12 位力矩）。", flush=True)
                return
            time.sleep(0.05)
        raise TimeoutError("读取机械臂固件版本超时，无法确认 MIT 协议；未发送使能指令。")

    def close(self):
        self.set_gravity_compensation(False)

    def get_state(self) -> RobotState:
        with self._lock:
            high = self.piper.GetArmJointMsgs().joint_state
            # SDK 高速反馈 pos 本身为 rad；不要再按 JointCtrl 编码比例换算。
            joints = [getattr(high, f"joint_{i}") / self.RAD_TO_SDK_JOINT for i in range(1, 7)]
            gripper = self._read_gripper()
        return RobotState(now_s(), [float(v) for v in joints], float(gripper))

    def set_gravity_compensation(self, enabled: bool):
        if enabled and self._gravity_thread is None:
            # 在调用线程内确认模型可用，初始化失败时不能误报补偿已开启。
            self._ensure_pinocchio()
            print("[机械臂] 启动重力补偿线程。", flush=True)
            self._gravity_stop.clear()
            self._gravity_thread = threading.Thread(target=self._gravity_loop, daemon=True)
            self._gravity_thread.start()
        elif not enabled and self._gravity_thread is not None:
            print("[机械臂] 停止重力补偿线程。", flush=True)
            self._gravity_stop.set()
            self._gravity_thread.join(timeout=2.0)
            self._gravity_thread = None
            self._hold_current_position(self.config.gravity_exit_hold_s)

    def move_home(self):
        self.set_gravity_compensation(False)
        state = self.get_state()
        start = np.asarray(state.joints + [state.gripper], dtype=np.float64)
        target = np.asarray(self.config.initial_position, dtype=np.float64)
        max_delta = float(np.max(np.abs(target - start)))
        steps = max(1, int(math.ceil(max_delta / 0.005)))
        rate = Rate(self.config.control_hz)
        log_every = max(1, int(self.config.home_log_interval_s * self.config.control_hz))
        print(f"[机械臂] MIT回零起点(rad): {np.array2string(start, precision=4)}", flush=True)
        print(f"[机械臂] MIT回零目标(rad): {np.array2string(target, precision=4)}", flush=True)
        print(f"[机械臂] MIT回零最大差值={max_delta:.6f}, 步长上限=0.005, steps={steps}", flush=True)
        print(
            f"[机械臂] MIT回零 kp={self.config.home_mit_kp}, kd={self.config.home_mit_kd}, vel=0, torque=0",
            flush=True,
        )
        for i in range(1, steps + 1):
            alpha = i / steps
            pos = start + (target - start) * alpha
            self._send_mit_position(pos)
            if i == 1 or i == steps or i % log_every == 0:
                feedback_state = self.get_state()
                feedback = np.asarray(feedback_state.joints + [feedback_state.gripper], dtype=np.float64)
                print(
                    f"[机械臂] MIT回零进度 {alpha * 100:5.1f}% "
                    f"cmd(rad)={np.array2string(pos, precision=4)} "
                    f"fb(rad)={np.array2string(feedback, precision=4)}",
                    flush=True,
                )
            rate.sleep()
        hold_steps = max(0, int(self.config.home_hold_s * self.config.control_hz))
        if hold_steps > 0:
            print(f"[机械臂] MIT保持初始位 {self.config.home_hold_s:.1f}s...", flush=True)
        for i in range(hold_steps):
            self._send_mit_position(target)
            if i == hold_steps - 1:
                feedback_state = self.get_state()
                feedback = np.asarray(feedback_state.joints + [feedback_state.gripper], dtype=np.float64)
                print(f"[机械臂] MIT保持结束反馈(rad): {np.array2string(feedback, precision=4)}", flush=True)
            rate.sleep()
        final_state = self.get_state()
        final = np.asarray(final_state.joints + [final_state.gripper], dtype=np.float64)
        print(f"[机械臂] MIT回零结束反馈(rad): {np.array2string(final, precision=4)}", flush=True)

    def _send_joint_position(self, position: Sequence[float]):
        # 如果现场 SDK 确认 JointCtrl 使用 0.001deg，可通过配置改为 57295.7795。
        joints = [round(float(v) * float(self.config.joint_ctrl_factor)) for v in position[:6]]
        gripper = round(abs(float(position[6])) * self.M_TO_SDK_GRIPPER)
        with self._lock:
            self.piper.MotionCtrl_2(0x01, 0x01, 100, 0x00)
            self.piper.JointCtrl(*joints)
            self.piper.GripperCtrl(gripper, 1000, 0x01, 0)

    def _send_mit_position(self, joints: Sequence[float]):
        """使用 MIT 位置控制下发 6 个关节，速度和力矩均为 0。"""

        with self._lock:
            self.piper.MotionCtrl_2(0x01, self.MIT_MOVE_MODE, 0, 0xAD)
            gripper = round(abs(float(joints[6])) * self.M_TO_SDK_GRIPPER)
            for joint_id, joint_pos in enumerate(joints[:6], start=1):
                idx = joint_id - 1
                self.piper.JointMitCtrl(
                    joint_id,
                    float(joint_pos),
                    0,
                    float(self.config.home_mit_kp[idx]),
                    float(self.config.home_mit_kd[idx]),
                    0,
                )
            self.piper.GripperCtrl(gripper, 100, 0x01, 0)

    def _gravity_loop(self):
        try:
            self._ensure_pinocchio()
        except Exception as exc:
            print(f"[机械臂] 重力补偿初始化失败: {exc}", flush=True)
            return
        rate = Rate(self.config.control_hz)
        last_debug_t = 0.0
        print(
            f"[机械臂] 重力补偿运行中，ratio={self._ratio.tolist()} limit={self.config.gravity_torque_limit}",
            flush=True,
        )
        while not self._gravity_stop.is_set():
            try:
                with self._lock:
                    high = self.piper.GetArmHighSpdInfoMsgs()
                    # 高速反馈原始 pos 为 0.001rad；motor_speed 为 0.001rad/s。
                    joints = np.asarray([getattr(high, f"motor_{i}").pos / 1e3 for i in range(1, 7)], dtype=np.float64)
                    speeds = np.asarray([getattr(high, f"motor_{i}").motor_speed / 1e3 for i in range(1, 7)])
                torque = np.asarray(self._pin.gravity_compensation(joints, speeds, np.eye(3)))
                torque_limit = min(abs(float(self.config.gravity_torque_limit)), self.MIT_TORQUE_LIMIT)
                applied_torque = np.clip(
                    self._ratio * torque,
                    -torque_limit,
                    torque_limit,
                )
                with self._lock:
                    self.piper.MotionCtrl_2(0x01, self.MIT_MOVE_MODE, 0, 0xAD)
                    for joint_id, actual_torque in enumerate(applied_torque, start=1):
                        self.piper.JointMitCtrl(joint_id, 0, 0, 0, 0, float(actual_torque))
                    self.piper.GripperCtrl(gripper_code=0x00)
                now = time.perf_counter()
                if self.config.gravity_debug and now - last_debug_t >= 1.0:
                    print(
                        "[机械臂] gravity_debug "
                        f"q(rad)={np.array2string(joints, precision=4)} "
                        f"dq={np.array2string(speeds, precision=4)} "
                        f"tau={np.array2string(torque, precision=3)} "
                        f"cmd_tau={np.array2string(applied_torque, precision=3)}",
                        flush=True,
                    )
                    last_debug_t = now
            except Exception as exc:
                print(f"[机械臂] 重力补偿异常: {exc}", flush=True)
                time.sleep(0.05)
            rate.sleep()

    def _hold_current_position(self, hold_s: float):
        """退出重力补偿时短暂保持当前位置，避免力矩突然撤掉后下坠或模式跳变。"""

        if hold_s <= 0:
            return
        try:
            state = self.get_state()
            joints = np.asarray(state.joints, dtype=np.float64)
            steps = max(1, int(hold_s * self.config.control_hz))
            rate = Rate(self.config.control_hz)
            print(
                f"[机械臂] 退出重力补偿，MIT当前位置保持 {hold_s:.2f}s，"
                f"hold_pos(rad)={np.array2string(joints, precision=4)}",
                flush=True,
            )
            for _ in range(steps):
                with self._lock:
                    self.piper.MotionCtrl_2(0x01, self.MIT_MOVE_MODE, 0, 0xAD)
                    for joint_id, joint_pos in enumerate(joints, start=1):
                        self.piper.JointMitCtrl(
                            joint_id,
                            float(joint_pos),
                            0,
                            float(self.config.gravity_hold_kp),
                            float(self.config.gravity_hold_kd),
                            0,
                        )
                rate.sleep()
        except Exception as exc:
            print(f"[机械臂] 当前位置保持失败: {exc}", flush=True)

    def _ensure_pinocchio(self):
        if self._pin is not None:
            return
        self._add_local_sdk_paths()
        from piper_pinocchio import PiperPinocchio

        urdf_path = self._resolve_urdf_path()
        print(f"[机械臂] 加载重力补偿 URDF: {urdf_path}", flush=True)
        self._pin = PiperPinocchio(str(urdf_path))

    def _read_gripper(self) -> float:
        try:
            msg = self.piper.GetArmGripperMsgs().gripper_state.grippers_angle
            return msg / self.M_TO_SDK_GRIPPER
        except Exception:
            pass
        return 0.0

    def _safe_enable_status(self):
        try:
            return self.piper.GetArmEnableStatus()
        except Exception as exc:
            return f"读取失败: {exc}"

    def _add_local_sdk_paths(self):
        root = Path(__file__).resolve().parents[2]
        # Piper SDK 固定安装发行包，避免旧缓存目录遮蔽已验证的 V3 版本。
        for path in (root / "piper_gravity" / "gravity",):
            if str(path) not in sys.path:
                sys.path.insert(0, str(path))
                print(f"[机械臂] 已加入路径: {path}", flush=True)

    def _resolve_urdf_path(self) -> Path:
        configured = Path(self.config.urdf_path).expanduser()
        if configured.is_absolute() and configured.exists():
            return configured

        root = Path(__file__).resolve().parents[2]
        candidates = [
            Path.cwd() / configured,
            root / configured,
            root / "piper_gravity" / "gravity" / configured,
            root / "piper_gravity" / "gravity" / "piper_description" / "urdf" / "piper_description.urdf",
        ]
        for path in candidates:
            if path.exists():
                return path
        raise FileNotFoundError(
            "找不到重力补偿 URDF，请检查仓库 piper_gravity/gravity/piper_description/urdf/，"
            "或在 RobotConfig.urdf_path 配置绝对路径。"
        )


def build_robot(config: RobotConfig, mock: bool) -> BaseRobot:
    """根据配置创建机械臂控制器。"""

    return MockRobot(config) if mock else PiperRobot(config)
