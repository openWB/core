#!/usr/bin/env python3
from typing import Dict, TypedDict, Any

from modules.common.abstract_device import AbstractInverter
from modules.common.component_state import InverterState
from modules.common.component_type import ComponentDescriptor
from modules.common.fault_state import ComponentInfo, FaultState
from modules.common.simcount import SimCounter
from modules.common.store import get_component_value_store
from modules.devices.fronius.fronius_http_api.config import FroniusInverterSetup
from modules.common.utils.peak_filter import PeakFilter
from modules.common.component_type import ComponentType


class KwargsDict(TypedDict):
    device_id: int


class FroniusInverter(AbstractInverter):
    def __init__(self, component_config: FroniusInverterSetup, **kwargs: Any) -> None:
        self.component_config = component_config
        self.kwargs: KwargsDict = kwargs

    def initialize(self) -> None:
        self.__device_id: int = self.kwargs['device_id']
        self.sim_counter = SimCounter(self.__device_id, self.component_config.id, self.component_config.type)
        self.store = get_component_value_store(
            self.component_config.type, self.component_config.id,
            inverter_reports_pv_power=self.component_config.configuration.inverter_reports_pv_power)
        self.fault_state = FaultState(ComponentInfo.from_component_config(self.component_config))
        self.peak_filter = PeakFilter(ComponentType.INVERTER, self.component_config.id, self.fault_state)

    def update(self, response: Dict) -> None:
        # Rückgabewert ist die aktuelle Wirkleistung in [W].
        if isinstance(response, Exception):
            power = 0.0
        else:
            secondary_id = self.component_config.configuration.secondary_id
            try:
                if secondary_id is None:
                    power = float(response["Body"]["Data"]["Site"]["P_PV"]) * -1
                else:
                    secondary_data = response["Body"]["Data"]["SecondaryMeters"][str(secondary_id)]
                    if secondary_data["Category"] == "METER_CAT_WR":
                        power = float(secondary_data["P"]) * -1
                    else:
                        raise ValueError(f"Sekundäres Gerät {secondary_id} ist kein Wechselrichter.")
            except TypeError:
                # Ohne PV Produktion liefert der WR 'null', ersetze durch Zahl 0
                power = 0

        self.peak_filter.check_values(power)
        _, exported = self.sim_counter.sim_count(power)

        self.store.set(InverterState(
            power=power,
            exported=exported
        ))


component_descriptor = ComponentDescriptor(configuration_factory=FroniusInverterSetup)
