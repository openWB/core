from typing import Optional, Tuple

from control.consumer.consumer_data import ConsumerUsage
from helpermodules.auto_str import auto_str
from modules.common.consumer_setup import ConsumerSetup
from ..vendor import vendor_descriptor


class AnalogIoConfiguration:
    def __init__(self,
                 io_device: Optional[int] = None,
                 analog_output: Optional[str] = None) -> None:
        self.io_device = io_device
        self.analog_output = analog_output


@auto_str
class AnalogIo(ConsumerSetup[AnalogIoConfiguration]):
    def __init__(self,
                 name: str = "Analogausgang (I/O-Gerät)",
                 type: str = "analog_io",
                 id: int = 0,
                 configuration: Optional[AnalogIoConfiguration] = None,
                 usage: Tuple[ConsumerUsage, ...] = (ConsumerUsage.SUSPENDABLE_TUNABLE,),
                 **kwargs) -> None:
        super().__init__(name, type, id, vendor=vendor_descriptor.configuration_factory(
        ).type, configuration=configuration or AnalogIoConfiguration(), usage=usage, **kwargs)
