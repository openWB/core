from typing import Optional, Tuple

from control.consumer.consumer_data import ConsumerUsage
from helpermodules.auto_str import auto_str
from modules.common.consumer_setup import ConsumerSetup
from ..vendor import vendor_descriptor


class IoOutputConfiguration:
    def __init__(self,
                 io_device: Optional[int] = None,
                 output_type: Optional[str] = None,
                 output: Optional[str] = None,
                 invert: bool = False) -> None:
        self.io_device = io_device
        # "analog" oder "digital", entspricht dem Schlüssel in den Ausgängen des I/O-Geräts
        self.output_type = output_type
        self.output = output
        # nur bei digitalen Ausgängen: Der Ausgang ist bei ausgeschaltetem Verbraucher aktiv (aktiv-low)
        self.invert = invert


@auto_str
class IoOutput(ConsumerSetup[IoOutputConfiguration]):
    def __init__(self,
                 name: str = "Ausgänge (I/O-Gerät)",
                 type: str = "io_output",
                 id: int = 0,
                 configuration: Optional[IoOutputConfiguration] = None,
                 usage: Tuple[ConsumerUsage, ...] = (ConsumerUsage.SUSPENDABLE_TUNABLE,
                                                     ConsumerUsage.SUSPENDABLE_ONOFF,
                                                     ConsumerUsage.CONTINUOUS),
                 **kwargs) -> None:
        super().__init__(name, type, id, vendor=vendor_descriptor.configuration_factory(
        ).type, configuration=configuration or IoOutputConfiguration(), usage=usage, **kwargs)
