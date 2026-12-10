# daimon-tele 应用包

采集应用源码位于 `daimon_tele/`，测试位于 `test/`。完整项目入口见 [根目录 README](../README.MD)。

| 入口 | 功能 |
| --- | --- |
| `python -m daimon_tele.teleop_collect` | 机械臂、双相机、双触觉完整采集 |
| `python -m daimon_tele.tactile_collect` | 夹爪位置与左右触觉形变视频 |
| `bash bash/3.launch_collect.sh`（仓库根目录） | 自动加载本机配置的完整采集入口 |
| `bash bash/4.launch_tactile.sh`（仓库根目录） | 自动加载本机配置的精简采集入口 |

真实采集推荐保留完整仓库并以 editable 方式安装；应用 wheel 不包含旁边的厂商 SDK、URDF 与机器人模型。

```bash
# 在仓库根目录执行。
python -m pip install -e './daimon_tele[dev]'
bash scripts/test.sh -q
```

- [环境安装](../docs/SETUP.md)
- [操作和按键](../docs/USAGE.md)
- [数据格式与同步关系](../docs/DATA_FORMAT.md)
- [模块与开发说明](../docs/ARCHITECTURE.md)
- [排障](../docs/TROUBLESHOOTING.md)

正式采集启动会使能机械臂并开启重力补偿；只读检查使用完整采集入口的 `--check-only`。精简入口没有此参数。
