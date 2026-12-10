# Git 上传与克隆

## 仓库范围

以当前 `daimon` 根目录作为仓库。自有代码使用 MIT；第三方附件的再分发范围见 [第三方说明](THIRD_PARTY.md)，发布前须确认相应许可。提交应用代码、测试、脚本、文档、CAD/机器人模型，以及完整 Daimon SDK 和 Piper 固定版本发行包。

SDK 的 Linux/Windows、Python 3.8–3.11 运行库均保留；大约 64 MiB 的运行库通过 Git LFS 管理。`build/` 是 SDK 重复构建副本，`*.egg-info`、缓存、日志和实际采集数据不提交。本机 `sl_teleop/` 是独立嵌套仓库，也不加入此仓库。

`.gitattributes` 为 `.so/.pyd/.dll/.lib/.onnx/.pt/.seal/.whl` 配置 LFS。LFS 在 Git 内保存指针，实体文件随推送上传到远端 LFS 存储；远端需要支持 Git LFS。详见 [Git LFS](https://git-lfs.com/) 和 [官方配置说明](https://docs.github.com/en/repositories/working-with-files/managing-large-files/configuring-git-large-file-storage)。

## 本地检查与提交

```bash
# 在 daimon 根目录执行。
git lfs install --local
bash scripts/check.sh
git add -A
python3 scripts/check_repo.py
git diff --cached --stat
git lfs status
git commit -m "Organize teleoperation collection project and bundled SDK"
```

`check_repo.py` 检查暂存区是否混入数据/缓存，LFS 文件是否为有效指针，以及是否有大文件未经过 LFS。只有检查通过后再提交。

不要使用 `git add -f` 强制加入数据或 `build/`。增加 SDK 类型时同时更新 `.gitattributes`；规则必须先于大文件的首次提交生效。

## 连接远端并上传

先在托管平台准备仓库，将下面地址替换为实际 SSH 或 HTTPS 地址：

```bash
git remote -v
git remote add origin "你的仓库地址"
git push -u origin main
```

如果 `origin` 已存在，确认地址正确后使用 `git remote set-url origin "你的仓库地址"`。

如果远端已经有 README 等提交，先 `git fetch origin` 并确认远端默认分支。按实际分支名合并历史，例如 `git merge origin/main --allow-unrelated-histories`，处理冲突并提交后再 push；远端是 `master` 时替换分支名。不要强制推送覆盖远端已有提交。

正常的 `git push` 会通过本地 LFS 钩子上传对应对象。若远端拒绝 LFS 上传，应根据远端错误检查 LFS 支持、权限及存储额度，不要直接取消 LFS 后重复提交二进制副本。

## 在另一台机器克隆

```bash
git lfs install
git clone "你的仓库地址" daimon
cd daimon
git lfs pull
git lfs fsck
```

然后按 [环境安装](SETUP.md) 安装依赖和配置本机设备。仓库包含 SDK 本体，但不包含操作系统 NVIDIA 驱动、系统 libuvc、采集数据或目标 GPU 的 TensorRT 缓存。

首次推送后可在另一目录实际 clone 并运行离线测试，确认远端 LFS 对象可下载。只下载源码 ZIP 不保证取得 LFS 实体。
