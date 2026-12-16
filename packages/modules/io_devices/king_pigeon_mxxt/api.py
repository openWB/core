#!/usr/bin/env python3
from modules.common.abstract_device import DeviceDescriptor
from modules.common.configurable_io import ConfigurableIo
from modules.common.modbus import ModbusTcpClient_
from modules.common.modbus_output_io import create_modbus_output_io
from modules.io_devices.king_pigeon_mxxt.config import Mxxt
from modules.io_devices.king_pigeon_mxxt.model import get_model


def create_io(config: Mxxt) -> ConfigurableIo:
    return create_modbus_output_io(config, get_model, ModbusTcpClient_)


device_descriptor = DeviceDescriptor(configuration_factory=Mxxt)
