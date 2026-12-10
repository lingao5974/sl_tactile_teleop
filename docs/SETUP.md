# 环境安装与本机配置

## 运行范围

主采集程序面向 Linux、SocketCAN 和本机 USB 设备。当前验证环境为 Ubuntu 22.04 x86_64、Python 3.10、Piper 固件 `S-V1.9-1`、两台 Dabai DC1 和两颗 Daimon 触觉传感器。厂商 SDK 附带其他 Python 版本和 Windows 运行库，保留这些文件不代表本项目已经验证相应平台。

真实模式使用仓库内 URDF、网格模型及 SDK 路径，请保留完整目录并使用 editable 安装。

## 1. 获取完整仓库

完整 SDK 二进制直接随 Git 保存，不需要 LFS。当前 Gitee 仓库没有 LFS 服务，所以已采用普通 Git 存储。

```bash
git clone https://gitee.com/gaolin1/sl_teleop.git
cd sl_teleop
```

私有仓库需要配置认证；也可通过 `git@gitee.com:gaolin1/sl_teleop.git` 使用 SSH。安装前保留完整目录结构，详见 [上传与克隆](GIT_UPLOAD.md)。

## 2. 创建 Python 环境

以下命令均在仓库根目录执行。已有正常工作的 `daimeng` 环境可以直接使用，不需要重装。

```bash
conda create -n daimon-tele python=3.10 pip
conda activate daimon-tele
export PYTHONNOUSERSITE=1
python -m pip install -r requirements/dev.txt
```

基础依赖可以运行 mock 和离线测试。`requirements.txt` 安装基础应用，`requirements/dev.txt` 安装开发工具，`requirements/hardware.txt` 安装完整硬件依赖并引用内部的版本约束。项目与触觉 SDK 统一使用 `opencv-contrib-python`，不要额外安装多个提供 `cv2` 的 pip 包。已有 Conda OpenCV 环境可使用 `--no-deps` 安装本项目，前提是依赖已经齐全。

## 3. 安装机械臂和触觉依赖

```bash
# 仓库随附当前使用的 Piper SDK 完整发行包。
python -m pip install ./vendor/piper_sdk/piper_sdk-0.7.0a1-py3-none-any.whl
python -m pip install -c requirements/constraints.txt -e './daimon_tele[robot]'

# 本机 GPU 采集配置；先确保 NVIDIA 驱动/CUDA 环境可用。
python -m pip install -c requirements/constraints.txt './SDK_Publish_1.2.10[gpu]'
nvidia-smi
python -m dmrobotics trt rebuild
```

Piper SDK 为 `0.7.0a1`，使用 V3 MIT 接口；Pinocchio 的 pip 包名是 `pin`，导入名是 `pinocchio`。TensorRT 引擎需要在目标机器生成，不把本机引擎缓存当作通用模型复制。

只做 CPU 调试时可安装 `./SDK_Publish_1.2.10` 并传入 `--backend cpu`；CPU 下的完整触觉推理帧率需要重新验证。

## 4. 系统依赖与设备权限

```bash
sudo apt install can-utils v4l-utils ethtool libusb-1.0-0
ip -details link show
ls -l /dev/v4l/by-id/
ldconfig -p | grep libuvc
```

默认相机后端需要 **libuvc 0.0.7**。本机已有 `/usr/local/lib/libuvc.so.0`；新机器可按 [libuvc 官方构建说明](https://github.com/libuvc/libuvc) 安装。libuvc 使用 `/dev/bus/usb`，仅有 `/dev/video*` 权限不一定足够；设备权限按厂商提供的 udev 规则配置。ROS1 不是默认采集的依赖。

## 5. 绑定本机配置

```bash
bash bash/0.configure_devices.sh
# 仅双触觉使用：bash bash/0.configure_devices.sh --profile tactile
# 只查看设备：bash bash/0.configure_devices.sh --list
```

按编号选择相机和左右触觉后确认保存。脚本自动创建配置，保留已有 CAN/输出设置并备份旧文件；不打开设备流或使能机械臂。更换设备后再次运行。需要手动配置时，可参照 `config/local.env.example`。

绑定脚本会记录当前 Python 路径；手动修改时，`PYTHON_BIN` 使用解释器绝对路径，可通过激活环境后运行 `command -v python` 查询。该文件使用 Bash 赋值语法，由启动脚本读取，不进入 Git。

| 配置 | 用途 / 默认值 |
| --- | --- |
| `PYTHON_BIN` | 指定解释器；未设置时优先已激活的 venv / 非 base Conda 环境，再尝试本机 daimeng 环境和 PATH |
| `CAN_NAME` / `CAN_BITRATE` | `can0` / `1000000` |
| `CAN_USB_PORT` | 多适配器时明确选择 USB 接口 |
| `CAMERA_BACKEND` | `libuvc`；也支持 `usb`（V4L2）和 `ros` |
| `CAMERA_F` / `CAMERA_L` | 前、左相机的稳定 `/dev/v4l/by-id/...` 路径 |
| `TACTILE_RIGHT` / `TACTILE_LEFT` | 右、左触觉序列号 |
| `OUTPUT_DIR` | 完整采集目录，默认 `daimon_tele/data` |
| `TACTILE_OUTPUT_DIR` | 夹爪触觉采集目录，默认 `daimon_tele/data/tactile_pos` |
| `TARGET_HZ` | 默认 `90`；完整采集按每 3 行记录一帧相机，使用默认值维持 90:30 比例 |

环境变量也可以直接传入。存在 `local.env` 时，其中的赋值覆盖同名环境变量；命令行参数最后传入，优先于脚本生成的默认参数。可通过 `DAIMON_ENV_FILE` 指定另一份配置。

## 6. 检查

### 单独读取 Piper 反馈

下面测试只连接 CAN、查询固件和反馈，不使能机械臂、不发送运动指令：

```bash
python - <<'PY'
from daimon_tele.config import RobotConfig
from daimon_tele.robot import build_robot

robot = build_robot(RobotConfig(can_name="can0", enable_on_connect=False), mock=False)
try:
    robot.connect()
    print(robot.get_state())
finally:
    robot.close()
    if robot.piper is not None:
        robot.piper.DisconnectPort()
PY
```

将 `can0` 换成实际接口名。预期能识别固件并打印关节角和夹爪位置。接口 UP 不代表机械臂一定有反馈；固件查询超时应检查供电、CAN 线、接口名及集线器。

### 单独测试双触觉

将下面两处序列号换成自己的：

```bash
python SDK_Publish_1.2.10/dual_tactile_reader.py \
  --dev0 M26190174 --dev1 M2625400117 \
  --backend cuda --target_hz 90 --duration 5 \
  --defm --depth --shear --enable_force --force_mode pipeline
```

程序运行约 5 秒，打印双侧读取状态与帧信息。初始化和复位期间保持触觉表面无接触。需要窗口预览时追加 `--display`，并确保在有桌面显示的终端运行。

### 完整检查

```bash
bash scripts/test.sh -q
bash bash/3.launch_collect.sh --mock --duration 2 --output-dir /tmp/daimon_mock
bash bash/1.activate_can.sh
bash bash/3.launch_collect.sh --check-only
```

`--check-only` 不使能、不回零、不录制；完整模式传感器就绪后才连接机械臂。正式操作见 [采集使用说明](USAGE.md)。
