# Piper 重力补偿与机器人模型

本目录包含 `piper_pinocchio.py`、URDF/网格模型和历史独立示例。正式采集统一使用仓库根目录的启动脚本，见 [项目操作说明](../../docs/USAGE.md)。

- `piper_pinocchio.py`：使用当前 Python 环境的 Pinocchio 计算动力学。
- `piper_description/urdf/`：机器人 URDF，当前应用默认使用 `piper_description.urdf`。
- `piper_description/meshes/`：URDF 引用的网格资源，保留目录结构。
- `main.py`、`can_activate.sh`：历史独立示例，使用前需核对 CAN 名称、SDK 协议与控制参数；运行可能使能和控制机械臂。

本项目已验证的 Pinocchio pip 包为 `pin==4.1.0`，导入名为 `pinocchio`。安装命令及 Piper SDK 固定发行包见 [环境安装](../../docs/SETUP.md)。

当前 V3 采集实现及补偿参数位于 `daimon_tele/daimon_tele/robot.py` 和 `config.py`，不要将历史示例参数直接套用到不同固件。
