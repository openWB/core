import logging
from pathlib import Path


log = logging.getLogger(__name__)

BUS_SOURCES = ("/dev/ttyUSB0", "/dev/ttyUSB1", "/dev/ttyACM0", "/dev/serial0")


def get_serial_modbus_devices():
    tty_devices = list(Path("/dev/serial/by-path").glob("*"))
    log.debug("tty_devices"+str(tty_devices))
    # Neuere udev-Versionen legen für dasselbe Gerät mehrere by-path-Links an (z.B. "usb-..." und "usbv2-...").
    # Gezählt werden darf nur jedes tatsächliche Gerät einmal.
    resolved_devices = list(dict.fromkeys(str(file.resolve()) for file in tty_devices))
    log.debug("resolved_devices"+str(resolved_devices))
    counter = len(resolved_devices)
    return resolved_devices, counter
