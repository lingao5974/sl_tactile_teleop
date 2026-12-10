#!/usr/bin/env python3
"""检查 Git 暂存区中的数据、LFS 指针与未托管大文件，不访问硬件。"""

import re
import subprocess
from pathlib import Path, PurePosixPath


def git(*args, input=None):
    return subprocess.check_output(["git", *args], input=input)


def main():
    root = Path(__file__).resolve().parents[1]
    import os

    os.chdir(root)
    entries = git("ls-files", "--stage", "-z").split(b"\0")
    files = []
    errors = []
    for entry in entries:
        if not entry:
            continue
        meta, path = entry.split(b"\t", 1)
        mode, oid, stage = meta.split()
        name = path.decode()
        if stage != b"0" or mode == b"160000":
            errors.append(f"未合并文件或意外嵌套仓库: {name}")
        files.append((name, oid))
    if not files:
        print("暂存区没有文件，请先运行 git add -A。")
        return 1
    attrs = git(
        "check-attr", "--cached", "-z", "--stdin", "filter", input=b"".join(n.encode() + b"\0" for n, _ in files)
    ).split(b"\0")
    filters = {attrs[i].decode(): attrs[i + 2].decode() for i in range(0, len(attrs) - 1, 3)}
    sizes = git(
        "cat-file", "--batch-check=%(objectname) %(objectsize)", input=b"\n".join(oid for _, oid in files) + b"\n"
    )
    sizes = {oid: int(size) for oid, size in (line.split() for line in sizes.splitlines())}
    lfs_count = 0
    total = 0
    for name, oid in files:
        parts = PurePosixPath(name).parts
        forbidden = {
            "data",
            "datasets",
            "logs",
            "tmp",
            "__pycache__",
            "build",
            "dist",
            ".git",
            "sl_teleop",
            ".venv",
            ".pytest_cache",
            ".ruff_cache",
            ".mypy_cache",
        }
        if (
            any(p in forbidden or p.startswith("episode_") or p.endswith(".egg-info") for p in parts)
            or (len(parts) > 1 and parts[0] == "daimon_tele" and re.match(r"^\d{4}", parts[1]))
            or Path(name).suffix.lower()
            in {
                ".mp4",
                ".avi",
                ".mkv",
                ".mov",
                ".bag",
                ".mcap",
                ".pyc",
                ".h5",
                ".hdf5",
                ".npy",
                ".npz",
                ".pem",
                ".key",
            }
            or name in {"config/local.env", "readme.md"}
            or (name.startswith("config/local.env.") and name != "config/local.env.example")
        ):
            errors.append(f"不应提交的数据/缓存/配置: {name}")
        size = sizes[oid]
        total += size
        if Path(name).name in {"credentials.json", "secrets.json", "id_rsa", "id_ed25519"}:
            errors.append(f"不应提交的凭据文件: {name}")
        if Path(name).suffix in {".py", ".sh", ".md", ".example", ".json", ".toml"} and size < 1024 * 1024:
            content = git("cat-file", "blob", oid.decode())
            if re.search(rb"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----", content):
                errors.append(f"发现私钥内容: {name}")
            if re.search(rb"(?:ghp_|github_pat_)[A-Za-z0-9_]{30,}", content):
                errors.append(f"发现疑似访问令牌: {name}")
        if filters.get(name) == "lfs":
            lfs_count += 1
            if size > 1024:
                errors.append(f"LFS 文件仍是实体二进制，请重新 git add: {name}")
            else:
                content = git("cat-file", "blob", oid.decode())
                if not re.fullmatch(
                    rb"version https://git-lfs.github.com/spec/v1\noid sha256:[0-9a-f]{64}\nsize [0-9]+\n", content
                ):
                    errors.append(f"LFS 指针格式无效: {name}")
        elif size > 100 * 1024 * 1024:
            errors.append(f"超过当前仓库 100 MiB 单文件检查上限: {name}")
        elif size > 10 * 1024 * 1024 and not (
            name.startswith(("SDK_Publish_1.2.10/", "vendor/"))
            and Path(name).suffix.lower() in {".so", ".pyd", ".dll", ".lib", ".onnx", ".pt", ".seal", ".whl"}
        ):
            errors.append(f"超过 10 MiB 的非 SDK 大文件，请核对是否应提交: {name}")
    if errors:
        print("\n".join(errors))
        return 1
    print(f"检查通过：{len(files)} 个文件，{lfs_count} 个 LFS 指针，Git 内容 {total / 1024 / 1024:.2f} MiB。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
