# Daimon 机械臂与双触觉采集

用重力补偿手动示教 Piper 机械臂，同时记录关节角、夹爪开度、双侧触觉（90 Hz）和两路 Dabai RGB 视频（30 FPS）。相机通过 libuvc 直连 USB，无需 ROS。

| 手动示教 | 夹爪装配示意 | 双触觉夹爪实物 |
| :---: | :---: | :---: |
| [<img src="3D/20261210-200028.png" width="216" alt="操作员手动引导机械臂">](3D/20261210-200028.png) | [<img src="3D/20261210-200058.jpg" width="205" alt="夹爪与两侧手柄的装配图">](3D/20261210-200058.jpg) | [<img src="3D/20261210-200052.png" width="144" alt="触觉传感器和手柄安装在夹爪两侧">](3D/20261210-200052.png) |

`3D/` 目录提供两份用于 3D 打印的 STEP 模型：[夹爪](3D/夹爪.STEP)和[弧形夹爪手柄](3D/弧形夹爪手柄.STEP)。

夹爪打印完成后，装配前需在夹爪的预留孔中嵌入 **M3 热熔螺母**。

## 安装

已验证环境为 Ubuntu 22.04、Python 3.10、NVIDIA GPU。以下命令在仓库根目录执行，一次安装采集程序、Daimon 触觉 SDK 1.2.10、Piper SDK 0.7.0a1 和重力补偿依赖。

```bash
conda create -n daimon-tele python=3.10 pip
conda activate daimon-tele
sudo apt install can-utils v4l-utils ethtool libusb-1.0-0
nvidia-smi
python -m pip install -r requirements/hardware.txt
python -m dmrobotics trt rebuild
```

完整采集还需安装 **libuvc 0.0.7**。驱动、USB 权限和各 SDK 的单独安装步骤见[环境安装](docs/SETUP.md)。

## 绑定设备与测试

首次使用或更换设备后运行绑定脚本，按编号依次选**前相机、左相机、右触觉、左触觉**。确认后保存到 `config/local.env`。只接双触觉时使用 `--profile tactile`。

```bash
bash bash/0.configure_devices.sh
bash bash/1.activate_can.sh
```

接齐设备后运行只读检查，确认两路相机、双侧触觉和机械臂均有反馈。触觉复位时保持表面无接触。

```bash
bash bash/3.launch_collect.sh --check-only
```

也可以分别[测试机械臂反馈](docs/SETUP.md#单独读取-piper-反馈)或[测试双触觉读数](docs/SETUP.md#单独测试双触觉)。

## 启动采集

**两种模式都会使能机械臂、开启重力补偿并释放夹爪。** 启动前扶稳机械臂，清空运动范围，确保急停可触及。按需选择一个入口。

| 采集模式 | 启动命令 | 默认保存目录 |
| --- | --- | --- |
| 完整采集（机械臂、双相机、双触觉） | `bash bash/3.launch_collect.sh` | `daimon_tele/data/` |
| 夹爪开度与双侧触觉形变 | `bash bash/4.launch_tactile.sh` | `daimon_tele/data/tactile_pos/` |

按 **Enter** 开始一段，再按 **Enter** 保存。完整模式会在保存前自动回初始位，回位过程也会录入。精简模式原地结束。按 **e** 保存并退出。

[采集操作](docs/USAGE.md) · [数据格式](docs/DATA_FORMAT.md) · [常见问题](docs/TROUBLESHOOTING.md) · [参与开发](CONTRIBUTING.md)

自有代码与文档采用 [MIT 许可证](LICENSE)。厂商 SDK、机器人模型与 CAD 的授权见[第三方组件说明](docs/THIRD_PARTY.md)。
