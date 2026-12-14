from enum import Enum
from typing import Dict, Tuple, TypedDict

from modules.common.modbus import ModbusDataType


class OutputType(Enum):
    VOLTAGE = "voltage"  # 0-10V
    CURRENT = "current"  # 0-20mA


# Anteil des vollen Signalbereichs, der im Standardbereich nicht genutzt wird: 1-10V bzw. 4-20mA
LIVE_ZERO_FACTORS = {OutputType.VOLTAGE: 0.1, OutputType.CURRENT: 0.2}


class ModelDict(TypedDict):
    name: str
    output_type: OutputType
    min_value: int
    max_value: int
    # Ausgang -> Holding-Register
    outputs: Dict[str, int]
    data_type: ModbusDataType


def model_dict(name: str, output_type: OutputType, min_value: int, max_value: int,
               outputs: Dict[str, int], data_type: ModbusDataType) -> ModelDict:
    return {
        "name": name,
        "output_type": output_type,
        "min_value": min_value,
        "max_value": max_value,
        "outputs": outputs,
        "data_type": data_type
    }


class Model(Enum):
    N4Dac02 = model_dict("N4Dac02", OutputType.VOLTAGE, 0, 1000, {"AO1": 1}, ModbusDataType.INT_16)
    DA02 = model_dict("DA02", OutputType.VOLTAGE, 0, 4000, {"AO1": 500}, ModbusDataType.INT_16)
    M120T = model_dict("M120T", OutputType.VOLTAGE, 0, 4095, {"AO1": 0, "AO2": 1}, ModbusDataType.INT_16)
    AA02B = model_dict("AA02B", OutputType.CURRENT, 0, 4095, {"AO1": 500}, ModbusDataType.INT_16)


def get_model(name: str) -> ModelDict:
    try:
        return Model[name].value
    except KeyError:
        raise ValueError(f"Unbekanntes DAC-Modell: {name}") from None


def get_register_range(model: ModelDict, full_signal_range: bool) -> Tuple[int, int]:
    """Gibt den Registerbereich zurück, der 0-100% entspricht. Im Standardbereich (Live Zero, 1-10V bzw. 4-20mA)
    fehlt der untere Teil des vollen Signalbereichs (0-10V bzw. 0-20mA), damit Werte unterhalb des Bereichs einen
    Verbindungsfehler signalisieren."""
    min_value, max_value = model["min_value"], model["max_value"]
    if not full_signal_range:
        min_value = round(min_value + (max_value - min_value) * LIVE_ZERO_FACTORS[model["output_type"]])
    return min_value, max_value


def percent_to_register(percent: float, model: ModelDict, full_signal_range: bool) -> int:
    """Rechnet Prozent (0-100) des gewählten Signalbereichs in den Registerwert des Modells um."""
    min_value, max_value = get_register_range(model, full_signal_range)
    percent = max(0, min(100, round(percent)))
    return round(min_value + (max_value - min_value) * percent / 100)


def register_to_percent(register: float, model: ModelDict, full_signal_range: bool) -> int:
    """Rechnet den Registerwert des Modells in ganze Prozent (0-100) des gewählten Signalbereichs um."""
    min_value, max_value = get_register_range(model, full_signal_range)
    percent = round((register - min_value) * 100 / (max_value - min_value))
    return max(0, min(100, percent))
