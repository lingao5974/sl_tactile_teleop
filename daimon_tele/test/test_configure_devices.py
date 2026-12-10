"""验证只读枚举、位置选择和配置保存，使用虚拟 sysfs，不连接硬件。"""

import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from daimon_tele.configure_devices import Device, choose_device, discover_devices, main, save_config


def make_device(root: Path, number: int, serial: str, product: str):
    usb = root / "usb" / f"device{number}"
    interface = usb / "interface"
    interface.mkdir(parents=True)
    for name, value in {"idVendor": "1234", "serial": serial, "product": product}.items():
        (usb / name).write_text(value)
    node = root / "dev" / f"video{number}"
    node.parent.mkdir(exist_ok=True)
    node.touch()
    by_id = root / "by-id"
    by_id.mkdir(exist_ok=True)
    (by_id / f"usb-{serial}-video-index0").symlink_to(node)
    sysfs = root / "sysfs" / node.name
    sysfs.mkdir(parents=True)
    (sysfs / "device").symlink_to(interface)
    return node


def test_discovery_separates_tactile_and_deduplicates_aliases(tmp_path):
    node = make_device(tmp_path, 0, "M26190174", "N160MU2")
    make_device(tmp_path, 2, "CAMERA123", "Dabai DC1")
    (tmp_path / "by-id" / "alias-video-index0").symlink_to(node)
    (tmp_path / "by-id" / "broken-video-index0").symlink_to(tmp_path / "missing")
    devices = discover_devices(tmp_path / "by-id", tmp_path / "sysfs")
    assert len(devices) == 2
    assert {device.serial: device.tactile for device in devices} == {"M26190174": True, "CAMERA123": False}


def test_selection_rejects_invalid_numbers_and_supports_cancel():
    device = Device("/dev/camera", "serial", "Dabai", False)
    answers = iter(["invalid", "0", "2", "1"])
    assert choose_device("前相机", [device], lambda _: next(answers)) == device
    with pytest.raises(KeyboardInterrupt):
        choose_device("前相机", [device], lambda _: "q")


def test_save_preserves_other_settings_and_quotes_shell_values(tmp_path):
    config = tmp_path / "local.env"
    original = "# 用户配置\nCAN_NAME=can1\nOUTPUT_DIR='/data/my data'\nTACTILE_RIGHT=old\n"
    config.write_text(original)
    serial = "sensor $(echo unsafe) 'quoted'"
    save_config(config, {"TACTILE_RIGHT": serial, "PYTHON_BIN": "/path with space/python"})
    assert config.with_name("local.env.bak").read_text() == original
    assert "CAN_NAME=can1" in config.read_text()
    assert "OUTPUT_DIR='/data/my data'" in config.read_text()
    assert config.stat().st_mode & 0o777 == 0o600
    result = subprocess.check_output(
        ["bash", "-c", 'source "$1"; printf "%s" "$TACTILE_RIGHT"', "test", str(config)], text=True
    )
    assert result == serial


def test_list_and_missing_hardware_never_overwrite_existing_config(tmp_path):
    config = tmp_path / "local.env"
    config.write_text("CAN_NAME=can1\n")
    with patch("daimon_tele.configure_devices.discover_devices", return_value=[]):
        assert main(["--list", "--output", str(config)]) == 0
        with patch("sys.stdin.isatty", return_value=True):
            assert main(["--output", str(config)]) == 1
    assert config.read_text() == "CAN_NAME=can1\n"
    assert not config.with_name("local.env.bak").exists()


def test_interactive_save_binds_distinct_positions_and_keeps_can(tmp_path):
    config = tmp_path / "local.env"
    config.write_text("CAN_NAME=can1\n")
    cameras = [Device(f"/dev/camera{i}", f"CAM{i}", "Dabai", False) for i in range(2)]
    tactile = [Device(f"/dev/tactile{i}", f"M26190{i}", "N160MU2", True) for i in range(2)]
    with (
        patch("daimon_tele.configure_devices.discover_devices", return_value=cameras + tactile),
        patch("daimon_tele.configure_devices.choose_device", side_effect=cameras + tactile) as choose,
        patch("sys.stdin.isatty", return_value=True),
        patch("builtins.input", return_value="y"),
    ):
        assert main(["--output", str(config)]) == 0
    assert choose.call_args_list[1].args[1] == [cameras[1]]
    assert choose.call_args_list[3].args[1] == [tactile[1]]
    content = config.read_text()
    assert "CAMERA_F=/dev/camera0" in content and "CAMERA_L=/dev/camera1" in content
    assert "TACTILE_RIGHT=M261900" in content and "TACTILE_LEFT=M261901" in content
    assert "CAN_NAME=can1" in content


def test_cancel_does_not_create_config(tmp_path):
    config = tmp_path / "local.env"
    devices = [Device(f"/dev/{i}", f"M{i}", "N160MU2", True) for i in range(2)]
    with (
        patch("daimon_tele.configure_devices.discover_devices", return_value=devices),
        patch("daimon_tele.configure_devices.choose_device", side_effect=devices),
        patch("sys.stdin.isatty", return_value=True),
        patch("builtins.input", return_value="n"),
    ):
        assert main(["--profile", "tactile", "--output", str(config)]) == 0
    assert not config.exists()
