# 采集使用说明

命令均在仓库根目录执行。默认读取 `config/local.env`，详细配置见 [环境安装](SETUP.md)。

## 完整采集：机械臂 + 双相机 + 双触觉

```bash
bash bash/1.activate_can.sh
bash bash/3.launch_collect.sh --check-only
bash bash/3.launch_collect.sh
```

**正式启动在设备就绪后会使能机械臂、开启重力补偿并释放夹爪。操作人员需扶持机械臂，保持运动空间畅通并能使用急停。** `--check-only` 是读取检查；真实模式的 `--duration` 会运动和录制，不能替代读取检查。

进入交互界面后，重力补偿已运行，尚未记录数据。

| 按键 | 行为 |
| --- | --- |
| `s`（未录制） | 停止补偿，新建 episode，机械臂回初始位，等待传感器就绪 |
| `Enter`（未录制） | 开启补偿、复位双触觉、等待新帧、开始录制；未按 `s` 时自动新建 episode |
| `Enter`（录制中） | 停止补偿、回初始位，然后停止录制；回位过程包含在本段数据中 |
| `e` | 保存并退出，不主动回初始位 |
| `Ctrl+C` | 中断主循环并执行关闭流程 |

每段开始时双触觉会复位，保持传感器表面无接触，直到复位后的新帧就绪。复位失败时不会开始写盘。

当前 `RobotConfig.initial_position` 是六关节 `0 rad`、夹爪 `0.10 m`，不是七个零；修改前应确认机械机构和行程。退出时按控制器实现停止补偿并短暂保持当前位置，不能把进程退出当作物理急停。

默认保存到 `daimon_tele/data/episode_YYYYmmdd_HHMMSS/`。完整模式默认采样 90 Hz、相机视频 30 FPS。布局与时间轴见 [数据格式](DATA_FORMAT.md)。

```bash
# 指定其他存储位置。
bash bash/3.launch_collect.sh --output-dir /path/to/data
# 查看全部参数。
bash bash/3.launch_collect.sh --help
# 无硬件录制验证。
bash bash/3.launch_collect.sh --mock --duration 2 --output-dir /tmp/daimon_mock
```

自动完整采集模式 `--duration N` 的顺序为：回初始位 → 开启补偿 → 录制 → 停止录制 → 停止补偿 → 回初始位。它与交互模式再次按 Enter 的回位记录顺序不同。

## 精简采集：夹爪位置 + 双触觉形变

```bash
bash bash/1.activate_can.sh
bash bash/4.launch_tactile.sh
```

此入口同样会使能机械臂并持续开启重力补偿，夹爪保持失能、允许手动开合。它不启动相机、不回初始位、不记录关节状态，仅保存 `tactile_pos.csv` 与左右 `defm.mp4`，不计算触觉力、深度或剪切。

| 按键 | 行为 |
| --- | --- |
| `Enter` | 开始一段；再次按下保存本段；再次开始会新建目录 |
| `e` / `q` / `Ctrl+C` | 保存并退出 |

默认目录为 `daimon_tele/data/tactile_pos/`。每段开始前复位双触觉，停止时等待后台队列写完并核对视频帧数。

```bash
bash bash/4.launch_tactile.sh --mock --duration 1 --output-dir /tmp/daimon_tactile_mock
bash bash/4.launch_tactile.sh --help
```

该精简入口没有 `--check-only` 参数。需要整套硬件只读检查时使用 `3.launch_collect.sh --check-only`。

## 本机设备映射

| 位置 | 序列号 / 接口 | 程序名称 |
| --- | --- | --- |
| 前相机 | `CC1T3530063` | `camera_f` |
| 左相机 | `CC1365304FY` | `camera_l` |
| 右触觉（更换后的传感器） | `M26190174` | `dev0` / `sensor_right` |
| 左触觉 | `M2625400117` | `dev1` / `sensor_left` |
| Piper | `can0`，1 Mbps | V3 MIT，固件 `S-V1.9-1` |

上述序列号是当前默认配置；首次使用或更换设备后运行 `bash bash/0.configure_devices.sh` 重新绑定，不要使用容易随拔插变化的 `/dev/videoN` 编号。

## ROS1 兼容入口

需要已有 ROS1/camera_ws 工作区：先运行 `bash bash/2.launch_camera.sh`，再运行完整采集脚本并添加 `--camera-backend ros`。默认订阅 `/camera_f/color/image_raw` 与 `/camera_l/color/image_raw`。本机 libuvc 模式不需要此步骤。

`bash/can_muti_activate.sh` 和 `piper_gravity/gravity/main.py` 是历史独立示例，不是本机推荐采集入口；其中硬件映射应在使用前按实际设备配置。
