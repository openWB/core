"""Gemeinsame Umsetzung für I/O-Geräte, deren analoge und digitale Ausgänge per Modbus TCP gesetzt werden und aus dem
Modell der Konfiguration folgen."""

import logging
from typing import Callable, Dict, List, Optional, TypedDict, Union

from dataclass_utils import asdict
from helpermodules.pub import Pub
from modules.common.analog_output import AnalogOutputDict, percent_to_register, register_to_percent
from modules.common.component_state import IoState
from modules.common.configurable_io import ConfigurableIo
from modules.common.io_setup import IoDeviceSetup
from modules.common.modbus import ModbusTcpClient_

log = logging.getLogger(__name__)

IoPins = Dict[str, Union[Dict[str, bool], Dict[str, float], Dict[str, None]]]


class ModelDict(TypedDict):
    name: str
    analog_outputs: Dict[str, AnalogOutputDict]
    # digitaler Ausgang -> Coil-Adresse (Funktionscode 1 und 5), 1 = Ausgang aktiv bzw. Kontakt geschlossen
    digital_outputs: Dict[str, int]


GetModel = Callable[[str], ModelDict]


def model_dict(name: str, analog_outputs: Dict[str, AnalogOutputDict],
               digital_outputs: Optional[Dict[str, int]] = None) -> ModelDict:
    return {
        "name": name,
        "analog_outputs": analog_outputs,
        "digital_outputs": digital_outputs or {}
    }


def init_output(get_model: GetModel, model: str) -> IoPins:
    """Die Ausgänge ergeben sich aus dem Modell."""
    settings = get_model(model)
    return {"analog": {output: 0 for output in settings["analog_outputs"]},
            "digital": {output: False for output in settings["digital_outputs"]}}


def init_full_signal_range(get_model: GetModel, model: str, current: Optional[Dict[str, bool]] = None
                           ) -> Dict[str, bool]:
    """Der Signalbereich wird pro analogem Ausgang des Modells eingestellt. Bereits eingestellte Werte bleiben
    erhalten."""
    current = current or {}
    try:
        analog_outputs = get_model(model)["analog_outputs"]
    except ValueError:
        return dict(current)
    return {output: bool(current.get(output, False)) for output in analog_outputs}


def get_pins(io: Dict[str, Dict]) -> Dict[str, set]:
    return {kind: set(io.get(kind, {})) for kind in ("analog", "digital")}


def sync_outputs_with_model(config: IoDeviceSetup, get_model: GetModel) -> None:
    """Die Ausgänge ergeben sich aus dem Modell. Weichen sie oder die Signalbereiche in der gespeicherten Konfiguration
    ab, zum Beispiel nach einem Wechsel des Modells, wird die Konfiguration korrigiert und neu veröffentlicht."""
    try:
        expected_output = init_output(get_model, config.configuration.model)
    except ValueError:
        # unbekanntes Modell, wird beim Zugriff auf das Gerät gemeldet
        return
    full_signal_range = init_full_signal_range(get_model, config.configuration.model,
                                               config.configuration.full_signal_range)
    if (get_pins(config.output) != get_pins(expected_output) or
            full_signal_range != config.configuration.full_signal_range):
        config.output = expected_output
        config.configuration.full_signal_range = full_signal_range
        Pub().pub(f"openWB/set/system/io/{config.id}/config", asdict(config))


def create_modbus_output_io(config: IoDeviceSetup, get_model: GetModel,
                            create_client: Callable[[str, int], ModbusTcpClient_]) -> ConfigurableIo:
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
            for output, value in (digital_output or {}).items():
                modbus_client.write_single_coil(model["digital_outputs"][output], bool(value),
                                                unit=config.configuration.modbus_id)

    def initializer() -> None:
        nonlocal client
        client = None
        if config.configuration.host:
            client = create_client(config.configuration.host, config.configuration.port)

    sync_outputs_with_model(config, get_model)
    return ConfigurableIo(config=config, component_reader=read, component_writer=write,
                          initializer=initializer, error_handler=initializer)
