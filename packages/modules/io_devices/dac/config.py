from typing import Dict, Optional, Union

from helpermodules.auto_str import auto_str
from modules.common.io_setup import IoDeviceSetup
from modules.io_devices.dac.model import Model, get_model


class DacConfiguration:
    def __init__(self,
                 host: Optional[str] = None,
                 port: int = 502,
                 modbus_id: int = 1,
                 model: str = Model.N4Dac02.name,
                 full_signal_range: Optional[Dict[str, bool]] = None) -> None:
        self.host = host
        self.port = port
        self.modbus_id = modbus_id
        self.model = model
        # pro Ausgang: False = Standardbereich (1-10V bzw. 4-20mA, "Live Zero"), True = voller Bereich
        self.full_signal_range = init_full_signal_range(model, full_signal_range)


def init_input() -> Dict[str, Union[Dict[str, bool], Dict[str, float], Dict[str, None]]]:
    return {"analog": {}, "digital": {}}


def init_full_signal_range(model: str, current: Optional[Dict[str, bool]] = None) -> Dict[str, bool]:
    """Der Signalbereich wird pro Ausgang des Modells eingestellt. Bereits eingestellte Werte bleiben erhalten."""
    current = current or {}
    try:
        analog_outputs = get_model(model)["analog_outputs"]
    except ValueError:
        return dict(current)
    return {output: bool(current.get(output, False)) for output in analog_outputs}


def init_output(model: str) -> Dict[str, Union[Dict[str, bool], Dict[str, float], Dict[str, None]]]:
    """Die Ausgänge ergeben sich aus dem Modell."""
    settings = get_model(model)
    return {"analog": {output: 0 for output in settings["analog_outputs"]},
            "digital": {output: False for output in settings["digital_outputs"]}}


@auto_str
class Dac(IoDeviceSetup[DacConfiguration]):
    def __init__(self,
                 name: str = "Digital-Analog-Wandler (DAC)",
                 type: str = "dac",
                 id: int = 0,
                 configuration: Optional[DacConfiguration] = None,
                 input: Optional[Dict[str, Union[Dict[str, bool], Dict[str, float], Dict[str, None]]]] = None,
                 output: Optional[Dict[str, Union[Dict[str, bool], Dict[str, float], Dict[str, None]]]] = None) -> None:
        configuration = configuration or DacConfiguration()
        if input is None:
            input = init_input()
        if output is None:
            output = init_output(configuration.model)
        super().__init__(name, type, id, configuration, input=input, output=output)
