#!/usr/bin/env python3
import logging
from typing import Iterable, Union

from modules.common import req
from modules.common.abstract_device import DeviceDescriptor
from modules.common.component_context import SingleComponentUpdateContext
from modules.common.configurable_device import ComponentFactoryByType, ConfigurableDevice, MultiComponentUpdater
from modules.devices.generic.json.counter import JsonCounter
from modules.devices.generic.json.inverter import JsonInverter
from modules.devices.zendure.zendure.bat import ZendureBat
from modules.devices.zendure.zendure.config import (Zendure, ZendureBatSetup, ZendureCounterSetup,
                                                    ZendureInverterSetup)

log = logging.getLogger(__name__)
ZendureComponent = Union[ZendureBat, JsonCounter, JsonInverter]


def create_device(device_config: Zendure):
    def create_bat(component_config: ZendureBatSetup) -> ZendureBat:
        return ZendureBat(component_config=component_config, device_id=device_config.id, device_config=device_config)

    def create_counter(component_config: ZendureCounterSetup) -> JsonCounter:
        return JsonCounter(component_config=component_config, device_id=device_config.id)

    def create_inverter(component_config: ZendureInverterSetup) -> JsonInverter:
        return JsonInverter(component_config=component_config, device_id=device_config.id)

    def update_components(components: Iterable[ZendureComponent]):
        response = req.get_http_session().get(device_config.configuration.url, timeout=5).json()
        for component in components:
            with SingleComponentUpdateContext(component.fault_state):
                component.update(response)

    return ConfigurableDevice(
        device_config,
        component_factory=ComponentFactoryByType(bat=create_bat, counter=create_counter, inverter=create_inverter),
        component_updater=MultiComponentUpdater(update_components)
    )


device_descriptor = DeviceDescriptor(configuration_factory=Zendure)
