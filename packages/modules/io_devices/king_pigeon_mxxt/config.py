from typing import Dict, Optional

from helpermodules.auto_str import auto_str
from modules.common import modbus_output_io
from modules.common.io_setup import IoDeviceSetup
from modules.common.modbus_output_io import IoPins
from modules.io_devices.king_pigeon_mxxt.model import Model, get_model


class MxxtConfiguration:
    def __init__(self,
                 host: Optional[str] = None,
                 port: int = 502,
                 modbus_id: int = 1,
                 model: str = Model.M120T.name,
                 full_signal_range: Optional[Dict[str, bool]] = None) -> None:
        self.host = host
        self.port = port
        self.modbus_id = modbus_id
        self.model = model
        # pro analogem Ausgang: False = Standardbereich (1-10V, "Live Zero"), True = voller Bereich (0-10V)
        self.full_signal_range = init_full_signal_range(model, full_signal_range)


def init_input() -> IoPins:
    return {"analog": {}, "digital": {}}


def init_full_signal_range(model: str, current: Optional[Dict[str, bool]] = None) -> Dict[str, bool]:
    return modbus_output_io.init_full_signal_range(get_model, model, current)


def init_output(model: str) -> IoPins:
    return modbus_output_io.init_output(get_model, model)


@auto_str
class Mxxt(IoDeviceSetup[MxxtConfiguration]):
    def __init__(self,
                 name: str = "King Pigeon MxxT",
                 type: str = "king_pigeon_mxxt",
                 id: int = 0,
                 configuration: Optional[MxxtConfiguration] = None,
                 input: Optional[IoPins] = None,
                 output: Optional[IoPins] = None) -> None:
        configuration = configuration or MxxtConfiguration()
        if input is None:
            input = init_input()
        if output is None:
            output = init_output(configuration.model)
        super().__init__(name, type, id, configuration, input=input, output=output)
