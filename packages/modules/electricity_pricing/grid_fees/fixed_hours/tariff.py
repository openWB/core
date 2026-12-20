#!/usr/bin/env python3
from modules.electricity_pricing.timebased_tariffs.fixed_hours.tariff \
    import create_electricity_tariff as create_electricity_tariff_dynamic
from modules.electricity_pricing.grid_fees.fixed_hours.config import FixedHoursGridFee
from modules.common.abstract_device import DeviceDescriptor
from modules.common.component_state import TariffState


def create_electricity_tariff(config: FixedHoursGridFee):
    updater = create_electricity_tariff_dynamic(config)
    if config.configuration.net:
        return updater

    def gross_updater() -> TariffState:
        state = updater()
        factor = 1 + config.configuration.tax / 100
        state.prices = {timestamp: price * factor for timestamp, price in state.prices.items()}
        return state
    return gross_updater


device_descriptor = DeviceDescriptor(configuration_factory=FixedHoursGridFee)
