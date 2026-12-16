#!/usr/bin/env python3
import logging
from typing import Optional, Tuple

from control import data as control_data
from control.io_device import IoOutputRequests
from modules.common.abstract_device import DeviceDescriptor
from modules.common.configurable_consumer import ConfigurableConsumer, SetLimitData
from modules.common.configurable_io import ConfigurableIo
from modules.consumers.generic.io_output.config import IoOutput

log = logging.getLogger(__name__)

ANALOG_REQUIRED = 'Bei der Verwendung "Stufenlos regelbar" muss ein analoger Ausgang ausgewählt werden.'
DIGITAL_REQUIRED = ('Bei der Verwendung "Schaltbar (Ein/Aus)" und "Dauerverbraucher" muss ein digitaler Ausgang '
                    'ausgewählt werden.')


def power_to_percent(power: Optional[float], max_power: float) -> int:
    """Rechnet die Leistung in W in ganze Prozent (0-100) der maximalen Leistung des Verbrauchers um."""
    if not power or max_power <= 0:
        return 0
    return max(0, min(100, round(power / max_power * 100)))


def create_consumer(config: IoOutput):
    def get_output_of_io_device(output_type: str, wrong_type_message: str) -> Tuple[int, str]:
        io_device_id = config.configuration.io_device
        output = config.configuration.output
        if io_device_id is None or output is None or config.configuration.output_type is None:
            raise ValueError("Es ist kein I/O-Gerät oder kein Ausgang konfiguriert.")
        if config.configuration.output_type != output_type:
            raise ValueError(wrong_type_message)
        io_device = control_data.data.system_data.get(f"io{io_device_id}")
        if not isinstance(io_device, ConfigurableIo):
            raise ValueError(f"Das I/O-Gerät {io_device_id} wurde nicht gefunden.")
        if output not in io_device.config.output[output_type]:
            raise ValueError(f"Der Ausgang {output} ist beim I/O-Gerät {io_device.config.name} nicht vorhanden.")
        return io_device_id, output

    def check_requests(io_output_requests: Optional[IoOutputRequests]) -> IoOutputRequests:
        if io_output_requests is None:
            raise ValueError("Der Ausgang des I/O-Geräts kann hier nicht gesetzt werden.")
        return io_output_requests

    def set_power_limit(power_limit: float, data: SetLimitData) -> None:
        io_output_requests = check_requests(data.io_output_requests)
        io_device_id, output = get_output_of_io_device("analog", ANALOG_REQUIRED)
        # Der Wertebereich des Ausgangs (zum Beispiel mit oder ohne Live Zero) ist Sache des I/O-Geräts.
        io_output_requests.set_analog(io_device_id, output, power_to_percent(power_limit, data.max_power))

    def switch(io_output_requests: Optional[IoOutputRequests], on: bool) -> None:
        io_output_requests = check_requests(io_output_requests)
        io_device_id, output = get_output_of_io_device("digital", DIGITAL_REQUIRED)
        # Der Ausgang ist bei eingeschaltetem Verbraucher aktiv, mit der Option "invertieren" bei ausgeschaltetem.
        io_output_requests.set_digital(io_device_id, output, on != config.configuration.invert)

    return ConfigurableConsumer(consumer_config=config,
                                set_power_limit=set_power_limit,
                                switch_on=lambda io_output_requests: switch(io_output_requests, True),
                                switch_off=lambda io_output_requests: switch(io_output_requests, False),
                                sets_io_outputs=True)


device_descriptor = DeviceDescriptor(configuration_factory=IoOutput)
