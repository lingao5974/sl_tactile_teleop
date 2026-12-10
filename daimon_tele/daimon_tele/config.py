#!/usr/bin/env python3

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class RobotConfig:
    """机械臂连接与回零参数。"""

    can_name: str = "can_left"
    initial_position: tuple[float, float, float, float, float, float, float] = (
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
        0.10,
    )
    home_duration_s: float = 3.0
    control_hz: float = 200.0
    state_hz: float = 90.0
    joint_ctrl_factor: float = 57295.7795
    home_step_interval: float = 0.01
    enable_on_connect: bool = True
    enable_timeout_s: float = 10.0
    urdf_path: Path = Path("piper_description/urdf/piper_description.urdf")
    home_log_interval_s: float = 0.5
    home_hold_s: float = 1.0
    home_mit_kp: tuple[float, float, float, float, float, float] = (20.0, 20.0, 20.0, 10.0, 10.0, 10.0)
    home_mit_kd: tuple[float, float, float, float, float, float] = (1.0, 1.0, 1.0, 0.5, 0.5, 0.5)
    # S-V1.8-3 起主控内部处理 1~3 轴 b=4 的力矩系数，不再在应用中除以 4。
    # 将原 S-V1.8-2 的 (0.25, 0.25, 0.3) 换算为 (1.0, 1.0, 1.2)。
    # https://github.com/agilexrobotics/pyAgxArm/blob/master/docs/piper/firmware_reference.md
    gravity_ratio: tuple[float, float, float, float, float, float] = (1.0, 1.0, 1.2, 1.25, 2.2, 1.25)
    gravity_torque_limit: float = 16.0  # V3 MIT 协议力矩编码范围 [-16, 16]
    gravity_hold_kp: float = 8
    gravity_hold_kd: float = 0.6
    gravity_exit_hold_s: float = 0.5
    gravity_debug: bool = False


@dataclass
class CameraConfig:
    """双相机输入与视频保存参数，支持 ROS1 和直接 USB 读取。"""

    topic_f: str = "/camera_f/color/image_raw"
    topic_l: str = "/camera_l/color/image_raw"
    video_hz: float = 30.0
    codec: str = "mp4v"
    max_frame_age_s: float = 0.25
    backend: str = "ros"
    device_f: str = "/dev/v4l/by-id/usb-Sonix_Technology_Co.__Ltd._Dabai_DC1_CC1T3530063-video-index0"
    device_l: str = "/dev/v4l/by-id/usb-Sonix_Technology_Co.__Ltd._Dabai_DC1_CC1365304FY-video-index0"
    width: int = 640
    height: int = 480


@dataclass
class TactileConfig:
    """双触觉传感器参数。"""

    dev0: str = "0"
    dev1: str = "2"
    name0: str = "sensor_right"
    name1: str = "sensor_left"
    remote0: str = "192.168.127.10:50051"
    remote1: str = "192.168.127.10:50052"
    pc_host: str = "192.168.127.100"
    port0: int = 60000
    port1: int = 60001
    backend: str = "cuda"
    target_hz: float = 90.0
    force_mode: str = "pipeline"
    enable_deformation: bool = True
    enable_depth: bool = True
    enable_shear: bool = True
    enable_force: bool = True


@dataclass
class AppConfig:
    """采集程序总配置。"""

    output_dir: Path = Path("./data")
    robot: RobotConfig = field(default_factory=RobotConfig)
    camera: CameraConfig = field(default_factory=CameraConfig)
    tactile: TactileConfig = field(default_factory=TactileConfig)
    mock: bool = False
