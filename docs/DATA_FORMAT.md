# 数据格式与时间轴

## 完整采集

```text
episode_YYYYmmdd_HHMMSS/
├── robot.csv
├── tactile_force.csv
├── sync_index.csv
├── videos/
│   ├── camera_f.mp4
│   └── camera_l.mp4
└── tactile_videos/
    ├── sensor_right/{raw,defm,depth,shear}.mp4
    └── sensor_left/{raw,defm,depth,shear}.mp4
```

视频编码默认 `mp4v`。相机为 640×480、30 FPS；触觉 raw 为 640×480，形变/深度/剪切为 384×288，默认 90 FPS。真实尺寸来自 SDK；上述是当前设备的实测值。

### CSV 字段

| 文件 | 字段 | 含义 |
| --- | --- | --- |
| `robot.csv` | `sample_index` | 从 0 开始的统一采样行号 |
| | `timestamp` | 机械臂读取时的本机单调时钟，秒 |
| | `joint_1` … `joint_6` | 关节角，rad |
| | `gripper` | 夹爪开合位置，m |
| `tactile_force.csv` | `sample_index`, `timestamp` | 统一行号与采样时刻 |
| | `<sensor>_fid` | episode 内新触觉帧编号，从 1 开始；复用同一 SDK 帧时不递增 |
| | `<sensor>_sdk_fid` | 设备原始帧号，用于检查重复或跳帧 |
| | `<sensor>_fx/fy/fz/mx/my/mz` | SDK 六维力/力矩数值，单位和坐标系以传感器标定与 SDK 定义为准 |
| `sync_index.csv` | `sample_index`, `timestamp` | 统一行号与采样时刻 |
| | `camera_f_video_frame`, `camera_l_video_frame` | 从 0 开始的相机 MP4 帧号；非相机行为空 |
| | `camera_f_timestamp`, `camera_l_timestamp` | 相机帧接收时的本机单调时钟，秒 |
| | `sensor_right_fid`, `sensor_left_fid` | 与触觉力 CSV 相同的本段触觉帧编号 |

时间戳不是 Unix 时间，不能直接跨系统重启或跨机器比较；目录名采用创建时的系统日期时间。

### 90:30 采样关系

写盘按统一采样循环运行，每三行取一帧相机：

| `sample_index` | 相机 MP4 帧 | 触觉 MP4 帧 | 机器人 / 力 CSV |
| --- | --- | --- | --- |
| 0 | 0 | 0 | 第 0 行 |
| 1 | 空 | 1 | 第 1 行 |
| 2 | 空 | 2 | 第 2 行 |
| 3 | 1 | 3 | 第 3 行 |

完整停止会补齐三行小组，所以正常结束的 CSV 行数是 3 的倍数。传感器独立采样，记录器取各自最新值，**这不是硬件同步触发**。没有新触觉帧的某一拍可能复用上一帧，视频样本编号与 SDK 帧号不是同一个概念。保持默认 90 Hz 采样和 30 FPS 相机，才能维持当前编码与时间轴配置。

`defm.mp4`、`shear.mp4` 是黑底绿色箭头可视化，每 16 像素绘制箭头、位移放大 20 倍；`depth.mp4` 是深度乘 100 后裁剪到 0–255 的可视化。它们**不保存原始浮点形变/深度/剪切数组**。

### 异常段

运行中相机超过 0.25 秒没有新帧或读取源报错，会中止当前段并写入 `recording_error.txt`。该段仅包含中断前的数据，应在训练或分析前剔除或单独审查。现有完整记录器允许短时复用触觉帧；分析触觉质量时还应检查 `_sdk_fid` 和帧重复情况。

## 夹爪位置与双触觉形变采集

```text
episode_YYYYmmdd_HHMMSS_ffffff/
├── tactile_pos.csv
└── tactile_videos/
    ├── sensor_right/defm.mp4
    └── sensor_left/defm.mp4
```

```csv
index,pos
0,0.025000000
1,0.026000000
```

`index` 从 0 开始，与左右视频帧号一一对应；`pos` 单位为米。两路 MP4 的标称帧率为 `--target-hz`，默认 90 FPS。该格式不包含时间戳、关节数据、力或 raw 图像。

两路触觉仍然异步读取，可短时复用最近帧；数据超过 1 秒未更新、defm 缺失、夹爪未失能、视频创建失败或写盘队列满时明确报错。停止时排空队列并核对 CSV 行数与两路视频帧数。

## 数据与 Git

`data/`、`episode_*/`、日期命名的已有数据集和视频文件均被忽略。采集数据单独同步或备份，Git 仓库保存代码与 SDK。新建其他数据目录时先检查 `git status`，不要强制添加采集文件。
