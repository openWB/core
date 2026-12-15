from enum import Enum

from modules.common.analog_output import SignalType, analog_output
from modules.common.modbus_output_io import ModelDict, model_dict


class Model(Enum):
    N4Dac02 = model_dict("N4Dac02", {"AO1": analog_output(SignalType.VOLTAGE, 1, 1000)})
    DA02 = model_dict("DA02", {"AO1": analog_output(SignalType.VOLTAGE, 500, 4000)})
    AA02B = model_dict("AA02B", {"AO1": analog_output(SignalType.CURRENT, 500, 4095)})


def get_model(name: str) -> ModelDict:
    try:
        return Model[name].value
    except KeyError:
        raise ValueError(f"Unbekanntes DAC-Modell: {name}") from None
