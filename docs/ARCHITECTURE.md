# 代码结构与开发说明

## 仓库布局

```text
daimon/
├── README.MD                   # 项目入口
├── docs/                       # 安装、操作、数据格式、排障和 Git 上传
├── config/local.env.example    # 本机配置模板
├── bash/                       # CAN、完整采集、精简采集和 ROS 兼容脚本
├── scripts/                    # 离线测试与暂存区检查
├── daimon_tele/
│   ├── pyproject.toml          # Python 包及可选依赖
│   ├── daimon_tele/            # 采集程序
│   └── test/                   # 离线测试
├── SDK_Publish_1.2.10/         # 完整 Daimon SDK、运行库、模型及示例
├── vendor/piper_sdk/           # 固定版本 Piper SDK 安装包
├── piper_gravity/gravity/      # Pinocchio 计算、URDF 和网格模型
└── 3D/                        # 夹爪 CAD 文件
```

数据、日志、SDK 重复 `build/` 目录和 Python 缓存留在本机，不纳入 Git。

## 模块职责

| 模块 | 职责 |
| --- | --- |
| `configure_devices.py` | 只读枚举设备、交互位置绑定、原子保存与备份本机配置 |
| `config.py` | 机器人、相机、触觉与应用配置 |
| `teleop_collect.py` | 完整采集参数、启动检查、按键状态切换和清理 |
| `robot.py` | Piper V3 接口、反馈、回初始位、重力补偿及 mock |
| `camera.py` | ROS、OpenCV/V4L2、libuvc 与 mock 的统一相机接口 |
| `uvc_capture.py` | libuvc 0.0.7 的 ctypes 绑定、按 USB 序列号选择设备、MJPEG 解码 |
| `tactile.py` | 双触觉子进程、共享内存、复位与进程错误传播 |
| `recorder.py` | 完整模式 CSV、视频、三行小组同步索引 |
| `tactile_collect.py` | 夹爪位置 + 双 defm 的独立精简采集入口及后台写盘 |
| `keyboard.py` / `timing.py` | 终端按键与单调时钟调度 |
| `SDK_Publish_1.2.10/tactile_sensor_reader.py` | SDK 接入适配器，负责帧字段、频率和有序关闭 |

## 完整模式启动顺序

校验 CAN 与模型文件 → 加载 Pinocchio 模型 → 打开相机并预热 → 启动双触觉 → 等待所有传感器 → 连接机械臂并核对固件。

`--check-only` 在读取机械臂反馈后退出；正式模式随后进入补偿与按键流程。`ExitStack` 注册记录器、机械臂、触觉和相机的清理动作，启动中途失败也会释放已创建资源。

## 触觉进程与共享内存

每颗传感器独立使用一个 `spawn` 子进程，SDK/CUDA 在子进程内初始化。每侧使用 64 槽共享内存环形缓冲，覆盖 raw、deformation、depth、shear 和帧/力元数据；写入序号用于避免读到尚未写完的槽。

主进程按采样节拍读取最新完整帧。复位使用请求编号和完成事件，只有 SDK 复位后新帧发布成功才确认就绪。子进程致命错误通过状态队列上报，退出进程不会再以缓存帧冒充活动数据源。

Ctrl+C 由父进程处理，子进程通过停止事件退出。SDK 1.2.10 的适配器在释放相机句柄前先停止并等待图像/形变线程，避免并发 read/release；这一适配依赖该 SDK 的 `DMV1` 实现，升级 SDK 后要复测。

## 相机实现

默认 libuvc 后端在启动前从 `/dev/v4l/by-id` 对应的 sysfs 信息解析 USB VID/PID/序列号，再直接打开设备；不通过不稳定的数字视频编号绑定位置。每路连续预热 6 帧，启动最多 3 次尝试，正常运行后断流不自动重连跨越当前记录段。

OpenCV/V4L2 后端保留给兼容设备；本机 Dabai 前相机已复现首帧停流，默认使用 libuvc。ROS 后端兼容已有话题发布者。

## 开发与验证

```bash
bash scripts/test.sh -q
bash bash/3.launch_collect.sh --mock --duration 2 --output-dir /tmp/daimon_mock
bash bash/4.launch_tactile.sh --mock --duration 1 --output-dir /tmp/daimon_tactile_mock
```

离线测试覆盖 V3 帧编码、补偿/按键流程、启动清理、相机断流与重试、libuvc 资源释放和触觉进程故障。mock 验证可写盘与帧数关系，不等于真实传感器性能或机械臂运动测试。

整理代码时优先保留采集协议和硬件行为；不要用真实模式 `--duration` 代替自动化测试。修改共享内存布局、SDK、相机后端或补偿控制后，按实际变更补充对应验证。
