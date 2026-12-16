from enum import Enum

from modules.common.analog_output import SignalType, analog_output
from modules.common.modbus_output_io import ModelDict, model_dict


def mxxt_model(name: str, analog_outputs: int = 0, digital_outputs: int = 0) -> ModelDict:
    """Alle Modelle der Baureihe (Handbuch MxxT Series, Ver 2.0) haben dieselbe Registerbelegung und unterscheiden
    sich in der Anzahl der Kanäle:
    - analoge Ausgänge AO1, AO2: Holding-Register 0 und 1, 12 Bit (0-4095 entsprechen 0-10V)
    - digitale Ausgänge DO1-DO16: Coils 0-15 (Funktionscode 1 und 5), 1 = Kontakt geschlossen
    Die Eingänge der Modelle werden nicht unterstützt."""
    return model_dict(name,
                      {f"AO{channel}": analog_output(SignalType.VOLTAGE, channel - 1, 4095)
                       for channel in range(1, analog_outputs + 1)},
                      {f"DO{channel}": channel - 1 for channel in range(1, digital_outputs + 1)})


class Model(Enum):
    # 4 DI, 4 AI, 2 AO (0-10V), 4 DO
    M120T = mxxt_model("M120T", analog_outputs=2, digital_outputs=4)


def get_model(name: str) -> ModelDict:
    try:
        return Model[name].value
    except KeyError:
        raise ValueError(f"Unbekanntes Modell der Baureihe King Pigeon MxxT: {name}") from None
