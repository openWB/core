from enum import Enum
from typing import Dict, Optional, Tuple, TypedDict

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


class ModelDict(TypedDict):
    name: str
    analog_outputs: Dict[str, AnalogOutputDict]
    # digitaler Ausgang -> Coil-Adresse (Funktionscode 1 und 5)
    digital_outputs: Dict[str, int]


def analog_output(signal_type: SignalType, register: int, max_value: int, min_value: int = 0,
                  data_type: ModbusDataType = ModbusDataType.INT_16) -> AnalogOutputDict:
    return {
        "signal_type": signal_type,
        "register": register,
        "min_value": min_value,
        "max_value": max_value,
        "data_type": data_type
    }


def model_dict(name: str, analog_outputs: Dict[str, AnalogOutputDict],
               digital_outputs: Optional[Dict[str, int]] = None) -> ModelDict:
    return {
        "name": name,
        "analog_outputs": analog_outputs,
        "digital_outputs": digital_outputs or {}
    }


class Model(Enum):
    N4Dac02 = model_dict("N4Dac02", {"AO1": analog_output(SignalType.VOLTAGE, 1, 1000)})
    DA02 = model_dict("DA02", {"AO1": analog_output(SignalType.VOLTAGE, 500, 4000)})
    # King Pigeon M120T (Handbuch MxxT Series, Ver 2.0):
    # - analoge Ausgänge AO1 und AO2: Holding-Register 0 und 1, 12 Bit (0-4095 entsprechen 0-10V)
    # - digitale Ausgänge DO1-DO4: Coils 0-3 (Funktionscode 1 und 5), 1 = Kontakt geschlossen
    M120T = model_dict("M120T",
                       {"AO1": analog_output(SignalType.VOLTAGE, 0, 4095),
                        "AO2": analog_output(SignalType.VOLTAGE, 1, 4095)},
                       digital_outputs={f"DO{pin}": pin - 1 for pin in range(1, 5)})
    AA02B = model_dict("AA02B", {"AO1": analog_output(SignalType.CURRENT, 500, 4095)})


def get_model(name: str) -> ModelDict:
    try:
        return Model[name].value
    except KeyError:
        raise ValueError(f"Unbekanntes DAC-Modell: {name}") from None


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
