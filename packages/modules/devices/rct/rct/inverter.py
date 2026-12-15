#!/usr/bin/env python3
from modules.common.abstract_device import AbstractInverter
from modules.common.component_state import InverterState
from modules.common.component_type import ComponentDescriptor
from modules.common.fault_state import ComponentInfo, FaultState
from modules.common.store import get_component_value_store
from modules.devices.rct.rct.config import RctInverterSetup
from modules.devices.rct.rct.rct_lib import RCT
from modules.common.utils.peak_filter import PeakFilter
from modules.common.component_type import ComponentType


class RctInverter(AbstractInverter):
    def __init__(self, component_config: RctInverterSetup) -> None:
        self.component_config = component_config

    def initialize(self) -> None:
        self.store = get_component_value_store(
            self.component_config.type, self.component_config.id,
            inverter_reports_pv_power=self.component_config.configuration.inverter_reports_pv_power)
        self.fault_state = FaultState(ComponentInfo.from_component_config(self.component_config))
        self.peak_filter = PeakFilter(ComponentType.INVERTER, self.component_config.id, self.fault_state)

    def update(self, rct_client: RCT) -> None:
        my_tab = []
        power1 = rct_client.add_by_name(my_tab, 'dc_conv.dc_conv_struct[0].p_dc')
        power2 = rct_client.add_by_name(my_tab, 'dc_conv.dc_conv_struct[1].p_dc')
        power3 = rct_client.add_by_name(my_tab, 'io_board.s0_external_power')
        # pLimit = rct_client.add_by_name(MyTab, 'p_rec_lim[2]')   # max. AC power according to RCT Power
        exported1 = rct_client.add_by_name(my_tab, 'energy.e_dc_total[0]')
        exported2 = rct_client.add_by_name(my_tab, 'energy.e_dc_total[1]')
        exported3 = rct_client.add_by_name(my_tab, 'energy.e_ext_total')

        # read all parameters
        rct_client.read(my_tab)
        power = (power1.value + power2.value + power3.value) * -1
        exported = (exported1.value + exported2.value + exported3.value)
        _, exported = self.peak_filter.check_values(power, None, exported)
        inverter_state = InverterState(
            power=power,
            exported=exported,
        )
        self.store.set(inverter_state)


component_descriptor = ComponentDescriptor(configuration_factory=RctInverterSetup)
