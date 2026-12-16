#!/usr/bin/env python3
import time
from typing import Dict, Optional
from modules.common.component_state import IoState
from modules.common.configurable_io import ConfigurableIo
from modules.io_devices.dimm_kit.config import IoLan, AnalogInputMapping, DigitalInputMapping, DigitalOutputMapping
from modules.common.version_by_telnet import get_version_by_telnet
from modules.common.modbus import ModbusDataType, ModbusTcpClient_
import logging
import socket

from modules.common.abstract_device import DeviceDescriptor

log = logging.getLogger(__name__)


VALID_VERSIONS = ["openWB DimmModul"]


def merge_digital_output(requested: Dict[str, bool], current: Optional[Dict[str, bool]]) -> Dict[str, bool]:
    """Ergänzt die angeforderten Ausgänge mit dem zuletzt gelesenen Zustand, damit immer alle Ausgänge in der
    Reihenfolge der Adressen mit einem einzigen Schreibzugriff gesetzt werden. Das Dimm-Kit verträgt keine
    schnell aufeinanderfolgenden Schreibzugriffe."""
    current = current or {}
    return {pin.name: requested.get(pin.name, current.get(pin.name, False))
            for pin in sorted(DigitalOutputMapping, key=lambda pin: pin.value)}


def create_io(config: IoLan):
    version = False
    client: ModbusTcpClient_

    def read() -> IoState:
        nonlocal version
        if version is False:
            try:
                parsed_answer = get_version_by_telnet(VALID_VERSIONS[0], config.configuration.host)
                for version in VALID_VERSIONS:
                    if version in parsed_answer:
                        version = True
                        log.debug("Firmware des openWB Dimm-& Control-Kit ist mit openWB software2 kompatibel.")
                    else:
                        version = False
                        raise ValueError
            except (ConnectionRefusedError, ValueError):
                log.exception("Dimm-Kit")
                raise Exception("Firmware des openWB Dimm-& Control-Kit ist nicht mit openWB software2 kompatibel. "
                                "Bitte den Support kontaktieren.")
            except socket.timeout:
                log.exception("Dimm-Kit")
                raise Exception("Die IP-Adresse ist nicht erreichbar. Bitte überprüfe die Einstellungen.")
        # analog inputs are configured as 0-5V (AI1-AI4) and 0-25mA (AI5-AI8) as default
        # the values are reported as integers in range of 0-1024
        with client:
            time.sleep(0.1)
            analog_read = client.read_input_registers(
                0x00, [ModbusDataType.UINT_16]*8, unit=config.configuration.modbus_id)
            analog_input = {getattr(AnalogInputMapping,
                                    f'AI{pin+1}').name: analog_read[pin] * 5 for pin in range(8)}
            time.sleep(0.1)
            digital_input_output_read = client.read_coils(0x00, 24, unit=config.configuration.modbus_id)
            digital_input = {
                getattr(DigitalInputMapping,
                        f'DI{pin+1}').name: digital_input_output_read[pin] for pin in range(8)}
            digital_output = {
                getattr(DigitalOutputMapping,
                        f'DO{pin-15}').name: digital_input_output_read[pin] for pin in range(16, 24)}
        return IoState(
            analog_input=analog_input,
            digital_input=digital_input,
            digital_output=digital_output
        )

    def write_digital_output(digital_output: Dict[str, bool]) -> None:
        with client:
            client.write_coils(DigitalOutputMapping[list(digital_output.keys())[0]].value,
                               list(digital_output.values()),
                               unit=config.configuration.modbus_id)

    def write(analog_output: Optional[Dict[str, float]], digital_output: Optional[Dict[str, bool]]) -> None:
        if not digital_output:
            return
        write_digital_output(merge_digital_output(digital_output, io.io_state.digital_output))

    def initializer():
        nonlocal client
        client = ModbusTcpClient_(config.configuration.host, config.configuration.port)
        write_digital_output(merge_digital_output(
            {}, {pin: bool(value) for pin, value in config.output["digital"].items()}))
    io = ConfigurableIo(config=config, component_reader=read, component_writer=write, initializer=initializer)
    return io


device_descriptor = DeviceDescriptor(configuration_factory=IoLan)
