from enum import Enum
from typing import Tuple, TypedDict

from modules.common.modbus import ModbusDataType


class SignalType(Enum):
    VOLTAGE = "voltage"  # 0-10V
    CURRENT = "current"  # 0-20mA


# Anteil des vollen Signalbereichs, der im Standardbereich nicht genutzt wird: 1-10V bzw. 4-20mA
LIVE_ZERO_FACTORS = {SignalType.VOLTAGE: 0.1, SignalType.CURRENT: 0.2}


class AnalogOutputDict(TypedDict):
    signal_type: SignalType
    # Holding-Register des Ausgangs
    register: int
    # Registerbereich, entspricht dem vollen Signalbereich (0-10V bzw. 0-20mA)
    min_value: int
    max_value: int
    data_type: ModbusDataType


def analog_output(signal_type: SignalType, register: int, max_value: int, min_value: int = 0,
                  data_type: ModbusDataType = ModbusDataType.INT_16) -> AnalogOutputDict:
    return {
        "signal_type": signal_type,
        "register": register,
        "min_value": min_value,
        "max_value": max_value,
        "data_type": data_type
    }


def get_register_range(output: AnalogOutputDict, full_signal_range: bool) -> Tuple[int, int]:
    """Gibt den Registerbereich zurück, der 0-100% des Ausgangs entspricht. Im Standardbereich (Live Zero, 1-10V bzw.
    4-20mA) fehlt der untere Teil des vollen Signalbereichs (0-10V bzw. 0-20mA), damit Werte unterhalb des Bereichs
    einen Verbindungsfehler signalisieren."""
    min_value, max_value = output["min_value"], output["max_value"]
    if not full_signal_range:
        min_value = round(min_value + (max_value - min_value) * LIVE_ZERO_FACTORS[output["signal_type"]])
    return min_value, max_value


def percent_to_register(percent: float, output: AnalogOutputDict, full_signal_range: bool) -> int:
    """Rechnet Prozent (0-100) des gewählten Signalbereichs in den Registerwert des Ausgangs um."""
    min_value, max_value = get_register_range(output, full_signal_range)
    percent = max(0, min(100, round(percent)))
    return round(min_value + (max_value - min_value) * percent / 100)


def register_to_percent(register: float, output: AnalogOutputDict, full_signal_range: bool) -> int:
    """Rechnet den Registerwert des Ausgangs in ganze Prozent (0-100) des gewählten Signalbereichs um."""
    min_value, max_value = get_register_range(output, full_signal_range)
    percent = round((register - min_value) * 100 / (max_value - min_value))
    return max(0, min(100, percent))
