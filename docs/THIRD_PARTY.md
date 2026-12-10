# 第三方组件与本地适配

| 组件 | 仓库位置 / 获取方式 | 用途 |
| --- | --- | --- |
| Daimon SDK 1.2.10 | `SDK_Publish_1.2.10/` | 触觉采集、模型、CUDA/TensorRT、PyArmor 与跨平台运行库 |
| Piper SDK 0.7.0a1 | `vendor/piper_sdk/piper_sdk-0.7.0a1-py3-none-any.whl` | 机械臂 V3 CAN 接口；随附完整发行包 |
| Piper 重力模型 | `piper_gravity/gravity/` | Pinocchio 计算、URDF、网格与历史示例 |
| libuvc 0.0.7 | 系统安装，本机 `/usr/local/lib/libuvc.so.0` | Dabai RGB 直接 USB 读取 |
| NumPy / OpenCV / Pinocchio 等 | Python/系统环境安装 | 数组、图像、运动学与动力学 |

保留厂商文件署名及发行包内许可证。本项目自有代码与文档使用根目录 MIT 许可证，署名为 lingao。该许可证不覆盖 `SDK_Publish_1.2.10/`、`vendor/`、`piper_gravity/` 和来源未确认的 CAD/模型文件。厂商组件的授权条款不因本项目采用 MIT 而改变。Daimon SDK 附件与机器人模型目录未提供明确的再分发 LICENSE 文件；公开发布这些附件前，应先取得或核实厂商允许公开再分发的授权。完整 SDK 按用户要求保留在当前待提交清单中，该清单并非对第三方授权的确认。

本项目适配包括：`tactile_sensor_reader.py` 的有序关闭、双触觉共享内存与复位管理、Piper V3 帧编码和补偿参数、libuvc 相机采集。厂商加密运行库与模型作为原始附件保存，不重新格式化或改写。

旧根目录 `piper_sdk/` 只有缓存和构建残留，不作为有效 SDK 源；使用随附 wheel 安装，版本由 `pyproject.toml` 固定。Piper 发行包来源见 [PyPI](https://pypi.org/project/piper-sdk/0.7.0a1/)，文件哈希记录在相邻 README。
