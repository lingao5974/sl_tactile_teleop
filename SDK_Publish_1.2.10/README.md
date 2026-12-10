# Daimon 触觉 SDK 1.2.10

本目录保留厂商 SDK 的 Python 模块、PyArmor 运行时、模型/计算运行库、Linux/Windows 二进制与示例。二进制文件通过 Git LFS 保存；克隆后先在仓库根目录运行 `git lfs pull`。

## 安装

从仓库根目录执行：

```bash
# CPU 调试。
python -m pip install ./SDK_Publish_1.2.10
# 本项目 GPU 环境，需先配置 NVIDIA 驱动/CUDA。
python -m pip install -c requirements/constraints.txt './SDK_Publish_1.2.10[gpu]'
python -m dmrobotics trt rebuild
```

项目验证使用 Python 3.10。本目录还保留其他 Python 版本运行库，其可用范围以厂商发行包为准。完整安装步骤见 [环境安装](../docs/SETUP.md)。

## 采集适配

`SDK_Publish_1.2.10/tactile_sensor_reader.py` 是上层可复用读取器，提供原图、形变、深度、剪切及力字段。项目在关闭流程中加入对 SDK 图像/形变线程的停止与等待，避免释放设备时与后台读取并发。升级 SDK 后应复测这个适配。

上层双传感器进程、复位同步与共享内存管理位于 `daimon_tele/daimon_tele/tactile.py`。正常采集使用仓库的启动脚本，见 [操作说明](../docs/USAGE.md)。

厂商加密模块与二进制保持原样。重复 `build/` 副本、日志和缓存不提交，相关说明见 [第三方组件](../docs/THIRD_PARTY.md)。
