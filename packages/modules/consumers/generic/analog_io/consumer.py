#!/usr/bin/env python3
import logging
from typing import Optional

from control import data as control_data
from modules.common.abstract_device import DeviceDescriptor
from modules.common.configurable_consumer import ConfigurableConsumer, SetLimitData
from modules.common.configurable_io import ConfigurableIo
from modules.consumers.generic.analog_io.config import AnalogIo

log = logging.getLogger(__name__)


def power_to_percent(power: Optional[float], max_power: float) -> int:
    """Rechnet die Leistung in W in ganze Prozent (0-100) der maximalen Leistung des Verbrauchers um."""
    if not power or max_power <= 0:
        return 0
    return max(0, min(100, round(power / max_power * 100)))


def create_consumer(config: AnalogIo):
    def get_output_of_io_device() -> tuple:
        io_device_id = config.configuration.io_device
        output = config.configuration.analog_output
        if io_device_id is None or output is None:
            raise ValueError("Es ist kein I/O-Gerät oder kein Ausgang konfiguriert.")
        io_device = control_data.data.system_data.get(f"io{io_device_id}")
        if not isinstance(io_device, ConfigurableIo):
            raise ValueError(f"Das I/O-Gerät {io_device_id} wurde nicht gefunden.")
        if output not in io_device.config.output["analog"]:
            raise ValueError(f"Der Ausgang {output} ist beim I/O-Gerät {io_device.config.name} nicht vorhanden.")
        return io_device_id, output

    def set_power_limit(power_limit: float, data: SetLimitData) -> None:
        if data.io_output_requests is None:
            raise ValueError("Der Ausgang des I/O-Geräts kann hier nicht gesetzt werden.")
        io_device_id, output = get_output_of_io_device()
        # Der Wertebereich des Ausgangs (zum Beispiel mit oder ohne Live Zero) ist Sache des I/O-Geräts.
        data.io_output_requests.set_analog(io_device_id, output, power_to_percent(power_limit, data.max_power))

    return ConfigurableConsumer(consumer_config=config,
                                set_power_limit=set_power_limit,
                                sets_io_outputs=True)


device_descriptor = DeviceDescriptor(configuration_factory=AnalogIo)
