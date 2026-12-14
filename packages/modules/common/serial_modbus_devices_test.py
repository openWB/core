from pathlib import Path
from unittest.mock import Mock

import pytest

from modules.common import serial_modbus_devices
from modules.common.serial_modbus_devices import get_serial_modbus_devices


@pytest.fixture
def by_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Echte Symlinks in einem temporären Verzeichnis, das als /dev/serial/by-path dient."""
    devices = tmp_path / "dev"
    devices.mkdir()
    links = tmp_path / "by-path"
    links.mkdir()
    monkeypatch.setattr(serial_modbus_devices, "Path", Mock(return_value=links))

    def add(link_name: str, device_name: str) -> None:
        device = devices / device_name
        device.touch()
        (links / link_name).symlink_to(device)
    return add


def test_no_devices(by_path):
    assert get_serial_modbus_devices() == ([], 0)


def test_single_link(by_path, tmp_path):
    by_path("platform-usb-0:1.5:1.0", "ttyACM0")

    devices, counter = get_serial_modbus_devices()

    assert devices == [str(tmp_path / "dev" / "ttyACM0")]
    assert counter == 1


def test_two_links_to_one_device_count_once(by_path, tmp_path):
    # Neuere udev-Versionen: "usbv2" und "usb" zeigen auf denselben Adapter
    by_path("platform-3f980000.usb-usbv2-0:1.5:1.0", "ttyACM0")
    by_path("platform-3f980000.usb-usb-0:1.5:1.0", "ttyACM0")

    devices, counter = get_serial_modbus_devices()

    assert devices == [str(tmp_path / "dev" / "ttyACM0")]
    assert counter == 1


def test_two_adapters_with_two_links_each_count_twice(by_path, tmp_path):
    by_path("platform-3f980000.usb-usbv2-0:1.4:1.0", "ttyACM0")
    by_path("platform-3f980000.usb-usb-0:1.4:1.0", "ttyACM0")
    by_path("platform-3f980000.usb-usbv2-0:1.5:1.0", "ttyACM1")
    by_path("platform-3f980000.usb-usb-0:1.5:1.0", "ttyACM1")

    devices, counter = get_serial_modbus_devices()

    assert sorted(devices) == [str(tmp_path / "dev" / "ttyACM0"), str(tmp_path / "dev" / "ttyACM1")]
    assert counter == 2
