# Git 上传与克隆

## 仓库范围与 SDK 存储

以当前项目根目录作为仓库。提交应用代码、测试、脚本、文档、CAD/机器人模型、完整 Daimon SDK 和 Piper 固定版本发行包。自有代码使用 MIT；第三方附件的再分发范围见 [第三方说明](THIRD_PARTY.md)。

当前 Gitee 仓库未开通 LFS，完整 SDK 已转换为普通 Git 二进制文件。35 个运行库/发行包共约 595 MB，最大单文件约 64 MiB；`.gitattributes` 将这些文件声明为 binary，避免换行转换。克隆本仓库不需要 Git LFS。

SDK 的 Linux/Windows、Python 3.8–3.11 运行库均保留。重复 `build/`、`*.egg-info`、缓存、日志、实际采集数据、旧 `readme.md` 和独立嵌套仓库 `sl_teleop/` 不提交。

## 检查与提交

```bash
bash scripts/check.sh
git add -A
python3 scripts/check_repo.py
git diff --cached --stat
git commit -m "Describe your change"
```

`check_repo.py` 检查数据/缓存、本机配置、凭据、意外嵌套仓库与过大文件。允许随附 SDK 二进制，当前单文件检查上限为 100 MiB；非 SDK 文件超过 10 MiB 时需要单独审查。

不要使用 `git add -f` 强制提交实际采集数据或重复构建产物。SDK 更新会增加 Git 历史大小，应固定版本并说明升级原因。

## 上传当前 Gitee 仓库

当前分支为 `master`，推送目标为 `gaolin1/sl_teleop`：

```bash
git remote -v
git push -u origin master
```

HTTPS 地址为 `https://gitee.com/gaolin1/sl_teleop.git`。本机已配置 SSH 认证时，可设置独立的推送地址：

```bash
git remote set-url --push origin git@gitee.com:gaolin1/sl_teleop.git
```

如果远端已有提交，先获取并合并；不要强制推送覆盖远端历史。首次上传已保留远端初始化提交。

## 克隆到新机器

```bash
git clone https://gitee.com/gaolin1/sl_teleop.git
cd sl_teleop
python -m pip install -r requirements/dev.txt
```

私有仓库需先配置认证，也可使用 SSH 克隆地址。然后按 [环境安装](SETUP.md) 安装真实硬件依赖，运行 `bash bash/0.configure_devices.sh` 绑定本机设备。

仓库含 SDK 本体，不含系统 NVIDIA 驱动、系统 libuvc、采集数据或目标 GPU 的 TensorRT 缓存。

## 其他支持 LFS 的托管平台

本仓库当前不要求 LFS。如果未来使用支持 LFS 的其他托管平台，可在独立分支上规划存储迁移；不要只添加 LFS 指针而漏传实体文件。Gitee 的当前 LFS 服务范围见 [官方说明](https://help.gitee.com/enterprise/code-manage/code-hosting/large-file-manage/git-lfs)。
