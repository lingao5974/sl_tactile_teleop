# 参与开发

## 安装开发环境

使用 Python 3.10 或 3.11，在仓库根目录执行：

```bash
python -m pip install -r requirements/dev.txt
python -m pip install piper-sdk==0.7.0a1
```

离线测试只使用 Piper 编码器，不连接 CAN；不需要 GPU、libuvc 或厂商二进制。真实硬件环境参见 [README](README.MD)。

## 代码规范

- 项目源码统一使用 Ruff 格式化，行宽 120，导入排序与 Python 3.10 类型语法由 `ruff.toml` 检查。
- 保持设备读取、硬件控制、数据记录和命令入口分层；注释和操作提示使用中文，命名表达实际职责。
- 对外函数和配置项写清单位、设备位置和错误条件；资源创建必须有对应关闭路径。
- 启动失败不得意外使能机械臂；测试不得连接或控制真实硬件。
- 厂商 SDK、加密模块与原始模型不做批量格式化；本项目的适配改动单独说明。
- 文档命令必须与实际参数一致；更改采样或输出结构时同步更新数据格式文档。

## 提交前检查

```bash
bash scripts/check.sh
git add -A
python3 scripts/check_repo.py
```

需要自动整理格式时执行 `python -m ruff format .`；可安全修复的规则执行 `python -m ruff check . --fix`，随后检查差异并运行测试。

新增测试应验证有意义的行为，例如资源释放、失败时禁止使能、设备位置映射或数据一致性，不用硬件运动验证普通重构。CI 对 Python 3.10/3.11 运行静态检查、离线测试及模拟录制；CI 配置见 `.github/workflows/ci.yml`。

## 文件与提交

采集数据、本机配置、密码、密钥、日志、缓存和重复构建产物不提交。完整厂商 SDK 的运行库按 `.gitattributes` 作为普通二进制文件保存。`config/local.env` 是本机生成配置，公开仓库只提供模板。

修改设备、SDK 版本或补偿参数时，在提交说明中写明原因和验证范围。涉及真实控制的修改需要补充现场验证结果；模拟通过不能代替实际补偿效果验证。
