# 常见问题

## 触觉 CUDA 报错 804

先运行 `nvidia-smi`。本机曾发生 NVIDIA 内核驱动与用户态驱动库版本不一致；完成驱动更新并重启后恢复，随后重新验证了双触觉 CUDA 数据。如果 `nvidia-smi` 正常而 SDK 初始化仍失败，检查 CUDA、CuPy、TensorRT 是否属于当前 Python 环境，并按需运行 `python -m dmrobotics trt rebuild`。

`Finish Reset` 表示触觉完成复位，不能据此判断相机也已就绪。以 `[检查] 所有传感器就绪` 和检查程序正常退出为准。

## 前相机 select timeout / 只出一帧

本机曾在 OpenCV、原生 V4L2 和 FFmpeg 中复现首帧停流，重复打开和关闭 USB 自动休眠不能可靠解决。启动脚本已默认使用 libuvc：

```bash
bash bash/3.launch_collect.sh --check-only
```

日志应显示 `已就绪（libuvc）`。若仍显示 V4L2 检查 `config/local.env`、`CAMERA_BACKEND` 和命令行覆盖。若 libuvc 也无法打开，检查以下信息：

```bash
ls -l /dev/v4l/by-id/
lsusb -t
ldconfig -p | grep libuvc
fuser -v /dev/video*
```

缺失设备路径需检查线缆、供电、序列号配置；`Permission denied` 需检查 USB 节点权限；`busy` 需关闭其他相机程序。采集进程退出后再启动下一次检查。

## CAN 不存在、未启用或无反馈

```bash
bash bash/1.activate_can.sh
ip -details -statistics link show can0
```

本机使用 1 Mbps。USB-CAN 拔插后需要重新激活。多个适配器时显式设置 `CAN_NAME` / `CAN_USB_PORT`，不靠枚举顺序猜测机械臂。接口 UP 只表示本机网卡已启用，不表示机械臂一定返回反馈。

固件查询超时时检查机械臂供电、CAN 线、USB 集线器和接口名。固件未确认前，完整模式不会发送使能指令。当前已验证 `S-V1.9-1`；协议参数不能直接套用旧固件。

## SDK 模块、动态库或模型缺失

```bash
git status
python3 scripts/check_repo.py
python -m pip show dmrobotics piper-sdk pin
```

确认使用 Python 3.10，且仓库 SDK 的 PyArmor 与 `bundle_bins/py310` 运行库是实体文件。SDK 库中原有的 `.pyd` 属于运行库，不能按 Python 缓存删除。旧 `piper_sdk/` 目录只剩缓存，主程序使用 `vendor/piper_sdk/` 中发行包安装的 V3 SDK。

项目的真实模式依赖仓库内模型路径，应使用 `pip install -e ./daimon_tele` 并保留 `piper_gravity/`；仅复制应用 Python 文件或只安装应用 wheel 不包含全部硬件资源。

## 停止时的断开提示

SDK 主动关闭时可能打印 `disconnected explicitly`，这是关闭流程的一部分。若出现 `KeyboardInterrupt` 子进程堆栈、`Fatal Python error` 或异常退出码，应确认使用当前版本的 `tactile.py` 和 SDK `tactile_sensor_reader.py`。程序会将异常退出报告为失败。

## 录制中断或帧数不一致

完整模式检查 `recording_error.txt`，并对照三个 CSV 的行数和 `sample_index`。精简模式会在停止时检查左右视频帧数与 `tactile_pos.csv` 行数。先排查磁盘空间、写盘速度、USB 断流和设备占用，出错段不要当作完整成功段使用。
