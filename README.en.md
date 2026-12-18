# Daimon Data Collection for the Piper Arm and Dual Tactile Sensors

[简体中文](README.MD) · **English**

Guide the Piper arm by hand with gravity compensation. The system records joint angles, gripper opening, tactile data from both Daimon sensors (90 Hz), and two Dabai RGB video streams (30 FPS). The cameras connect directly over USB through libuvc. No ROS installation is required.

| Hand-guided demonstration | Gripper assembly | Assembled tactile gripper |
| :---: | :---: | :---: |
| [<img src="3D/20261210-200028.png" width="216" alt="Operator guiding the Piper arm by hand">](3D/20261210-200028.png) | [<img src="3D/20261210-200058.jpg" width="205" alt="Gripper assembly with a trigger on each side">](3D/20261210-200058.jpg) | [<img src="3D/20261210-200052.png" width="144" alt="Daimon tactile sensors and triggers mounted on the gripper">](3D/20261210-200052.png) |

## Gripper parts list

| Part | Specification or print file | Quantity |
| --- | --- | ---: |
| Double-ended stud | M3 × 16 mm | 4 |
| Screw | M2 × 10 mm | 8 |
| Standard linear guide block | MGN7C | 2 |
| Nut | M3 | 8 |
| Screw | M3 × 16 mm | 4 |
| 3D-printed gripper jaw | [Gripper jaw (STEP)](3D/夹爪.STEP) | 4 |
| 3D-printed trigger | [Curved gripper handle (STEP)](3D/弧形夹爪手柄.STEP) | 4 |

Before assembly, install **M3 heat-set inserts** in the holes provided in the printed jaws.

## Head camera position

Mount the head camera at the top of the post on the edge of the workbench. Angle the lens down toward the grasping area. The lens center sits about **95 cm** above **the mounting surface at the base of the post**, and the bracket pivot sits about **100 cm** above it. Both heights are estimates from the tape measure in the photo below.

[<img src="docs/images/head-camera-position.png" width="330" alt="Tape measure showing the heights of the head camera lens and bracket pivot above the base of the post">](docs/images/head-camera-position.png)

During device setup, assign the head camera to the front camera slot (前相机, `camera_f`). Before recording, adjust the tilt so the gripper, target object, and placement area are all in view.

## Installation

The system has been tested on Ubuntu 22.04 with Python 3.10 and an NVIDIA GPU. Run these commands from the repository root to install the application, Daimon tactile SDK 1.2.10, Piper SDK 0.7.0a1, and gravity compensation dependencies.

```bash
conda create -n daimon-tele python=3.10 pip
conda activate daimon-tele
sudo apt install can-utils v4l-utils ethtool libusb-1.0-0
nvidia-smi
python -m pip install -r requirements/hardware.txt
python -m dmrobotics trt rebuild
```

Full recording also requires **libuvc 0.0.7**. See the [setup guide](docs/SETUP.md) for driver installation, USB permissions, and individual SDK setup.

## Assign and check devices

Run the device setup script on first use and whenever you replace a device. Select each device by number in this order — **front camera, left camera, right tactile sensor, left tactile sensor**. After confirmation, the script saves the assignments to `config/local.env`. Use `--profile tactile` if only the two tactile sensors are connected.

```bash
bash bash/0.configure_devices.sh
bash bash/1.activate_can.sh
```

With all devices connected, run the read-only check to verify both cameras, both tactile sensors, and arm feedback. Keep the tactile surfaces free of contact during reset.

```bash
bash bash/3.launch_collect.sh --check-only
```

You can also check [arm feedback](docs/SETUP.md#单独读取-piper-反馈) and [tactile readings](docs/SETUP.md#单独测试双触觉) separately.

## Record demonstrations

**Both modes enable the arm, start gravity compensation, and release the gripper.** Support the arm before launching, clear its range of motion, and keep the emergency stop within reach. Choose one mode.

| Recording mode | Command | Default output directory |
| --- | --- | --- |
| Full recording with the arm, both cameras, and both tactile sensors | `bash bash/3.launch_collect.sh` | `daimon_tele/data/` |
| Gripper opening and tactile deformation on both sides | `bash bash/4.launch_tactile.sh` | `daimon_tele/data/tactile_pos/` |

Press **Enter** to start an episode and **Enter** again to save it. In full mode, the arm returns to its initial pose before recording stops, so the episode includes the return motion. In tactile-only mode, recording ends in place. Press **e** to save and exit.

## Further reading (in Chinese)

[Operating instructions](docs/USAGE.md) · [Data format](docs/DATA_FORMAT.md) · [Troubleshooting](docs/TROUBLESHOOTING.md) · [Contributing](CONTRIBUTING.md)

The project's own code and documentation use the [MIT License](LICENSE). See [third-party components](docs/THIRD_PARTY.md) for the terms covering vendor SDKs, robot models, and CAD files.
