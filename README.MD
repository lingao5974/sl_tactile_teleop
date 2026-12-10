# Daimon：Piper 机械臂与双触觉数据采集

本项目连接一台 Piper 机械臂、两台 Dabai RGB 相机和两颗 Daimon USB 触觉传感器，支持重力补偿示教与按键采集。

**默认相机通过 libuvc 直接读取 USB 图像，不使用 ROS。无需启动 roscore、ROS 相机节点或 `2.launch_camera.sh`。** 代码保留 ROS 兼容选项，仅在显式指定 `--camera-backend ros` 时使用。

> 以下命令除特别说明外，都在仓库根目录执行。推荐 Ubuntu 22.04 x86_64 + Python 3.10。真实采集请保留完整仓库目录，使用 editable 安装。

## 1. 整体连接与采集流程

![设备连接与采集架构](docs/images/hardware.png)

| 设备 | 本机当前 ID / 接口 | 程序中的位置 |
| --- | --- | --- |
| Piper | `can0`，1 Mbps，固件 `S-V1.9-1` | 机械臂 |
| 前相机 | `CC1T3530063` | `camera_f` |
| 左相机 | `CC1365304FY` | `camera_l` |
| 右触觉（新传感器） | `M26190174` | `dev0` / `sensor_right` |
| 左触觉 | `M2625400117` | `dev1` / `sensor_left` |

新机器或更换设备时，需要修改自己的 ID，方法见第 5 节。

## 2. 获取仓库和准备环境

### 2.1 下载完整 SDK 文件

厂商运行库直接随 Git 仓库保存，不需要 Git LFS。本项目的 Gitee 仓库未开通 LFS，因此使用普通 Git 二进制文件，保证克隆后得到完整 SDK。

```bash
git clone https://gitee.com/gaolin1/sl_teleop.git
cd sl_teleop
```

私有仓库需要先配置认证；已配置 SSH 密钥时可使用 `git@gitee.com:gaolin1/sl_teleop.git`。完整触觉 SDK 位于 `SDK_Publish_1.2.10/`，Piper 发行包位于 `vendor/piper_sdk/`。

### 2.2 Python 和系统工具

```bash
conda create -n daimon-tele python=3.10 pip
conda activate daimon-tele
export PYTHONNOUSERSITE=1

sudo apt install can-utils v4l-utils ethtool libusb-1.0-0
python -m pip install -r requirements/dev.txt
```

已有正常工作的 `daimeng` 环境可以直接激活使用，无需重新创建。本文后续的 `python`、`pip` 都应来自同一个环境。首次绑定设备时，脚本会把当前解释器自动写入本机配置；重新创建环境后可再次运行绑定脚本。

项目统一使用 `opencv-contrib-python==4.10.0.84`，不要再同时安装多个提供 `cv2` 的 pip 包。基础安装使用 `requirements.txt`；开发环境使用 `requirements/dev.txt`；完整硬件环境可直接使用 `python -m pip install -r requirements/hardware.txt`。硬件版本约束由其内部引用，应用依赖的正式定义在 `pyproject.toml`。

## 3. 触觉传感器 SDK：安装和测试

### 3.1 安装 Daimon SDK 1.2.10

本机双触觉计算使用 CUDA，需要可用的 NVIDIA 驱动和与 SDK 兼容的 CUDA 环境。先确认：

```bash
nvidia-smi
```

能够正常显示 GPU 信息后安装 GPU 依赖，并在目标机器构建 TensorRT 引擎：

```bash
python -m pip install -c requirements/constraints.txt './SDK_Publish_1.2.10[gpu]'
python -m dmrobotics trt rebuild
```

确认安装版本：

```bash
python -c "from importlib.metadata import version; print('dmrobotics:', version('dmrobotics'))"
```

预期版本为 `1.2.10`。本机验证过 CuPy `13.6.0`、TensorRT `10.16.1.11`。引擎需要在实际使用的 GPU 上构建，SDK 安装本身不会安装系统 NVIDIA 驱动。

只做 CPU 调试可使用 `python -m pip install ./SDK_Publish_1.2.10`，运行时指定 `--backend cpu`；90 Hz 完整触觉计算以 CUDA 配置为准。

### 3.2 查询触觉 ID

两颗传感器接好 USB 和电源后执行：

```bash
python -c "from dmrobotics import listConnectedDevIDs; listConnectedDevIDs()"
```

输出中应能找到两颗设备的序列号，例如 `M26190174` 和 `M2625400117`。优先使用序列号，不用可能随拔插变化的数字设备编号。

### 3.3 单独测试双触觉，不启动机械臂和 RGB 相机

将下面两处序列号换成自己的：

```bash
python SDK_Publish_1.2.10/dual_tactile_reader.py \
  --dev0 M26190174 --dev1 M2625400117 \
  --backend cuda --target_hz 90 --duration 5 \
  --defm --depth --shear --enable_force --force_mode pipeline
```

程序运行约 5 秒，打印双侧读取状态与帧信息。初始化和复位期间保持触觉表面无接触。需要窗口预览时追加 `--display`，并确保在有桌面显示的终端运行。

排障：

- 查不到设备：检查 USB、电源和线缆。
- `cudaGetDeviceCount ... 804`：先检查 `nvidia-smi`；本机曾因驱动库与内核版本不一致导致此错误，完成更新并重启后恢复。
- SDK 动态库无法加载：确认仓库已完整克隆，并使用 Python 3.10。
- 程序报告 `Finish Reset` 只代表触觉复位完成，不代表整套系统都就绪。

## 4. Piper SDK：安装和测试

### 4.1 安装固定版本及重力模型依赖

```bash
python -m pip install ./vendor/piper_sdk/piper_sdk-0.7.0a1-py3-none-any.whl
python -m pip install -c requirements/constraints.txt -e './daimon_tele[robot]'
```

确认版本和 V3 接口：

```bash
python -c "from importlib.metadata import version; from piper_sdk import C_PiperInterface_V3; import pinocchio; print('piper-sdk:', version('piper-sdk')); print('V3 import OK')"
```

本项目使用 `piper-sdk==0.7.0a1` 的 **V3 MIT 接口**，当前机械臂固件为 `S-V1.9-1`。Pinocchio 的安装包名为 `pin`，Python 导入名为 `pinocchio`。重力补偿 URDF 与网格保存在 `piper_gravity/gravity/piper_description/`，不要只拷贝应用 Python 文件。

### 4.2 激活 CAN

机械臂上电并连接 USB-CAN 后执行：

```bash
bash bash/1.activate_can.sh
ip -details -statistics link show can0
```

默认波特率为 `1000000`，接口应为 UP。需要时脚本提示输入本机 sudo 密码。重新插拔 USB-CAN 后要再次执行激活脚本。多适配器时通过 `config/local.env` 的 `CAN_NAME` 和 `CAN_USB_PORT` 明确指定。

### 4.3 只读取机械臂反馈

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

## 5. 一条命令绑定相机与触觉位置

接好设备后，在已安装依赖的 Python 环境运行：

```bash
bash bash/0.configure_devices.sh
```

脚本自动识别 USB 相机和触觉序列号，按提示输入编号，依次选择：

1. 前相机；
2. 左相机；
3. 右手触觉；
4. 左手触觉。

最后确认保存即可。脚本自动写入 `config/local.env`，不需要复制设备路径或修改 Python 源码。左右位置由你确认；已经选过的设备不会在另一个位置重复出现。更换设备后重新运行同一命令。

```text
选择右手触觉：
  1. N160MU2 | 序列号 M26190174
  2. N160MU2 | 序列号 M2625400117
输入编号（q 取消）：1
```

原有 CAN/存储设置保留，旧配置备份为 `config/local.env.bak`；取消、设备不足或选择无效时不会覆盖配置。脚本仅读取设备属性，不启动视频流、不连接或使能机械臂。

只想查看设备，或只用双触觉采集：

```bash
bash bash/0.configure_devices.sh --list
bash bash/0.configure_devices.sh --profile tactile
```

只显示两颗触觉、没有相机时，先检查相机的 USB 与供电，或使用精简配置模式。默认以 `N160MU2` 识别当前型号触觉设备；其他型号需要扩展识别规则。相机由稳定 `/dev/v4l/by-id` 路径绑定，触觉由序列号绑定，不依赖容易变化的数字编号。

默认 libuvc 后端需要系统安装 **libuvc 0.0.7**：

```bash
ldconfig -p | grep libuvc
```

新机器安装方法见 [libuvc 项目](https://github.com/libuvc/libuvc)。libuvc 直接读取 USB MJPEG，**不使用 ROS**；设备权限需要允许访问相机 `/dev/bus/usb` 节点。本机曾在 V4L2 下出现首帧停流，因此保持脚本默认的 libuvc 后端。

需要自定义 CAN、输出目录或解释器时，可在脚本生成的 `config/local.env` 中修改相应项，见 [高级配置](docs/SETUP.md)。本机配置与备份均不上传。

## 6. 测试与启动

### 6.1 离线测试，不连接硬件

```bash
bash scripts/test.sh -q
bash bash/3.launch_collect.sh --mock --duration 2 --output-dir /tmp/daimon_mock
bash bash/4.launch_tactile.sh --mock --duration 1 --output-dir /tmp/daimon_tactile_mock
```

离线测试覆盖设备绑定、启动保护、协议编码、数据写盘与资源释放。2 秒完整 mock 生成三个 CSV 各 180 行、相机各 60 帧、8 路触觉视频各 180 帧；1 秒精简 mock 生成位置 CSV 90 行和左右 defm 视频各 90 帧。

### 6.2 全部设备只读检查

```bash
bash bash/1.activate_can.sh
bash bash/3.launch_collect.sh --check-only
```

预期日志包含两路相机 `已就绪（libuvc）`、双触觉连接/复位完成、机械臂固件与反馈，以及 `[检查] 完成，未使能机械臂、未发送运动指令。`。检查失败时先处理报错，再正式启动。

![安装、检查与启动流程](docs/images/startup.png)

### 6.3 正式启动：完整采集

**此命令会在设备就绪后使能机械臂、开启重力补偿并释放夹爪。操作人员需扶持机械臂，保持运动空间畅通并能使用急停。**

```bash
bash bash/3.launch_collect.sh
```

进入交互界面时已开启补偿，尚未录制：

| 按键 | 功能 |
| --- | --- |
| `s` | 停止补偿、创建一段、机械臂回初始位 |
| `Enter` | 开启补偿，复位双触觉后开始录制；未按 `s` 时自动新建一段 |
| 再按 `Enter` | 停止补偿、回初始位，然后保存结束本段；回位过程也在本段记录中 |
| `e` | 保存并退出，不主动回初始位 |
| `Ctrl+C` | 中断并执行关闭流程 |

触觉复位时保持表面无接触。当前初始位是六关节 `0 rad`、夹爪开度 `0.10 m`。真实模式 `--duration` 会回位和录制，不用于只读检查。

默认保存位置：

```text
daimon_tele/data/episode_时间/
├── robot.csv                       # 关节角 rad、夹爪开度 m
├── tactile_force.csv               # 双触觉帧号与六维力
├── sync_index.csv                  # 统一采样行号和相机帧索引
├── videos/
│   ├── camera_f.mp4
│   └── camera_l.mp4
└── tactile_videos/
    ├── sensor_right/{raw,defm,depth,shear}.mp4
    └── sensor_left/{raw,defm,depth,shear}.mp4
```

默认 90 Hz 采样，每 3 行记录一帧相机。各传感器独立采样，写盘时取最新值，不是硬件同步触发。defm/depth/shear MP4 保存可视化，不保存原始浮点数组。

### 6.4 正式启动：只采夹爪位置和双触觉 defm

```bash
bash bash/4.launch_tactile.sh
```

该入口同样使能机械臂并开启重力补偿，夹爪保持失能。它不启动 RGB 相机、不回初始位，只保存 `tactile_pos.csv` 和左右 `defm.mp4`。Enter 开始/结束一段，`e`、`q` 或 Ctrl+C 保存退出。默认位置是 `daimon_tele/data/tactile_pos/`。

## 7. 更多说明与上传

- [安装与系统依赖](docs/SETUP.md)
- [采集操作详解](docs/USAGE.md)
- [数据格式与字段](docs/DATA_FORMAT.md)
- [代码结构](docs/ARCHITECTURE.md)
- [开发与代码规范](CONTRIBUTING.md)
- [排障](docs/TROUBLESHOOTING.md)
- [验证记录](docs/VALIDATION.md)
- [Git 上传与克隆](docs/GIT_UPLOAD.md)
- [第三方 SDK 说明](docs/THIRD_PARTY.md)

本仓库入口文档为 `README.MD`。本机旧 `readme.md` 不上传；采集数据、日志、本机配置和重复构建产物也已由 `.gitignore` 排除。完整厂商运行库直接随 Git 提交上传，不需要 LFS。

## 8. 开发规范与许可证

项目自有代码与文档采用 [MIT License](LICENSE)，维护者署名为 `lingao`。完整厂商 SDK、重力模型和 CAD 文件保留原授权，**不纳入 MIT 授权范围**；厂商附件的公开再分发许可需确认，见 [第三方组件说明](docs/THIRD_PARTY.md)。

```bash
python -m pip install -r requirements/dev.txt
bash scripts/check.sh
```

统一检查包括 Ruff 代码规则、格式、导入顺序、Bash 语法和离线测试。`.github/workflows/ci.yml` 在 GitHub 上对 Python 3.10 / 3.11 自动执行检查；其他托管平台可直接运行同一检查脚本。详细约定见 [参与开发](CONTRIBUTING.md)。

采集数据、日志、开发缓存、设备绑定配置、密码和密钥等排除规则已在 `.gitignore` 按用途分组说明。提交前执行 `git add -A` 和 `python3 scripts/check_repo.py`，再次检查上传内容。
