#!/usr/bin/env python3
import logging
from typing import Dict, Optional

from dataclass_utils import asdict
from helpermodules.pub import Pub
from modules.common.abstract_device import DeviceDescriptor
from modules.common.component_state import IoState
from modules.common.configurable_io import ConfigurableIo
from modules.common.modbus import ModbusTcpClient_
from modules.io_devices.dac.config import Dac, init_full_signal_range, init_output
from modules.io_devices.dac.model import get_model, percent_to_register, register_to_percent

log = logging.getLogger(__name__)


def sync_outputs_with_model(config: Dac) -> None:
    """Die Ausgänge ergeben sich aus dem Modell. Weichen sie oder die Signalbereiche in der gespeicherten Konfiguration
    ab, zum Beispiel nach einem Wechsel des Modells, wird die Konfiguration korrigiert und neu veröffentlicht."""
    try:
        expected = init_output(config.configuration.model)
    except ValueError:
        # unbekanntes Modell, wird beim Zugriff auf das Gerät gemeldet
        return
    full_signal_range = init_full_signal_range(config.configuration.model, config.configuration.full_signal_range)
    if (set(config.output["analog"]) != set(expected["analog"]) or
            set(config.output["digital"]) != set(expected["digital"]) or
            full_signal_range != config.configuration.full_signal_range):
        config.output = expected
        config.configuration.full_signal_range = full_signal_range
        Pub().pub(f"openWB/set/system/io/{config.id}/config", asdict(config))


def create_io(config: Dac):
    client: Optional[ModbusTcpClient_] = None

    def is_full_signal_range(output: str) -> bool:
        return config.configuration.full_signal_range.get(output, False)

    def get_client() -> ModbusTcpClient_:
        if client is None:
            raise ValueError("Es ist keine IP-Adresse oder kein Hostname konfiguriert.")
        return client

    def read() -> IoState:
        model = get_model(config.configuration.model)
        analog_output: Dict[str, float] = {}
        with get_client() as modbus_client:
            for output, register in model["outputs"].items():
                value = modbus_client.read_holding_registers(
                    register, model["data_type"], unit=config.configuration.modbus_id)
                analog_output[output] = register_to_percent(value, model, is_full_signal_range(output))
        return IoState(analog_output=analog_output)

    def write(analog_output: Optional[Dict[str, float]], digital_output: Optional[Dict[str, bool]]) -> None:
        if not analog_output:
            return
        model = get_model(config.configuration.model)
        for output in analog_output:
            if output not in model["outputs"]:
                raise ValueError(f"Der Ausgang {output} ist beim Modell {config.configuration.model} nicht vorhanden.")
        with get_client() as modbus_client:
            for output, percent in analog_output.items():
                modbus_client.write_register(
                    model["outputs"][output], percent_to_register(percent, model, is_full_signal_range(output)),
                    model["data_type"], unit=config.configuration.modbus_id)

    def initializer() -> None:
        nonlocal client
        client = None
        if config.configuration.host:
            client = ModbusTcpClient_(config.configuration.host, config.configuration.port)

    sync_outputs_with_model(config)
    return ConfigurableIo(config=config, component_reader=read, component_writer=write,
                          initializer=initializer, error_handler=initializer)


device_descriptor = DeviceDescriptor(configuration_factory=Dac)
