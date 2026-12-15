#!/usr/bin/env python3
import logging
from typing import Callable, Dict, List, Optional, Union

from dataclass_utils import asdict
from helpermodules.pub import Pub
from modules.common.abstract_device import DeviceDescriptor
from modules.common.component_state import IoState
from modules.common.configurable_io import ConfigurableIo
from modules.common.modbus import ModbusTcpClient_
from modules.io_devices.dac.config import Dac, init_full_signal_range, init_output
from modules.io_devices.dac.model import get_model, percent_to_register, register_to_percent

log = logging.getLogger(__name__)


def get_pins(io: Dict[str, Dict]) -> Dict[str, set]:
    return {kind: set(io.get(kind, {})) for kind in ("analog", "digital")}


def sync_outputs_with_model(config: Dac) -> None:
    """Die Ausgänge ergeben sich aus dem Modell. Weichen sie oder die Signalbereiche in der gespeicherten Konfiguration
    ab, zum Beispiel nach einem Wechsel des Modells, wird die Konfiguration korrigiert und neu veröffentlicht."""
    try:
        expected_output = init_output(config.configuration.model)
    except ValueError:
        # unbekanntes Modell, wird beim Zugriff auf das Gerät gemeldet
        return
    full_signal_range = init_full_signal_range(config.configuration.model, config.configuration.full_signal_range)
    if (get_pins(config.output) != get_pins(expected_output) or
            full_signal_range != config.configuration.full_signal_range):
        config.output = expected_output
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

    def read_bits(read_bits_method: Callable[..., Union[bool, List[bool]]],
                  addresses: Dict[str, int]) -> Dict[str, bool]:
        first = min(addresses.values())
        bits = read_bits_method(first, max(addresses.values()) - first + 1, unit=config.configuration.modbus_id)
        if isinstance(bits, bool):
            bits = [bits]
        return {pin: bool(bits[address - first]) for pin, address in addresses.items()}

    def read() -> IoState:
        model = get_model(config.configuration.model)
        analog_output: Dict[str, float] = {}
        digital_output: Dict[str, bool] = {}
        with get_client() as modbus_client:
            for output, settings in model["analog_outputs"].items():
                value = modbus_client.read_holding_registers(
                    settings["register"], settings["data_type"], unit=config.configuration.modbus_id)
                analog_output[output] = register_to_percent(value, settings, is_full_signal_range(output))
            if model["digital_outputs"]:
                digital_output = read_bits(modbus_client.read_coils, model["digital_outputs"])
        return IoState(analog_output=analog_output or None, digital_output=digital_output or None)

    def write(analog_output: Optional[Dict[str, float]], digital_output: Optional[Dict[str, bool]]) -> None:
        if not analog_output and not digital_output:
            return
        model = get_model(config.configuration.model)
        for output in analog_output or {}:
            if output not in model["analog_outputs"]:
                raise ValueError(f"Der Ausgang {output} ist beim Modell {config.configuration.model} nicht vorhanden.")
        for output in digital_output or {}:
            if output not in model["digital_outputs"]:
                raise ValueError(f"Der Ausgang {output} ist beim Modell {config.configuration.model} nicht vorhanden.")
        with get_client() as modbus_client:
            for output, percent in (analog_output or {}).items():
                settings = model["analog_outputs"][output]
                modbus_client.write_register(
                    settings["register"], percent_to_register(percent, settings, is_full_signal_range(output)),
                    settings["data_type"], unit=config.configuration.modbus_id)
            # 1 = Kontakt geschlossen bzw. Ausgang aktiv
            for output, value in (digital_output or {}).items():
                modbus_client.write_single_coil(model["digital_outputs"][output], bool(value),
                                                unit=config.configuration.modbus_id)

    def initializer() -> None:
        nonlocal client
        client = None
        if config.configuration.host:
            client = ModbusTcpClient_(config.configuration.host, config.configuration.port)

    sync_outputs_with_model(config)
    return ConfigurableIo(config=config, component_reader=read, component_writer=write,
                          initializer=initializer, error_handler=initializer)


device_descriptor = DeviceDescriptor(configuration_factory=Dac)
