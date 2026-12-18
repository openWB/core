#!/usr/bin/env python3
from typing import Any, List, TypedDict

from modules.common import modbus
from modules.common.abstract_device import AbstractCounter
from modules.common.component_state import CounterState
from modules.common.component_type import ComponentDescriptor, ComponentType
from modules.common.fault_state import ComponentInfo, FaultState
from modules.common.modbus import ModbusDataType
from modules.common.utils.peak_filter import PeakFilter
from modules.common.store import get_component_value_store
from modules.devices.fronius.fronius_sunspec.config import FroniusSunspecConfiguration, FroniusSunspecCounterSetup
from modules.devices.fronius.fronius_sunspec.model_type import is_float


class KwargsDict(TypedDict):
    device_id: int
    client: modbus.ModbusTcpClient_
    device_config: FroniusSunspecConfiguration


class FroniusSunspecCounter(AbstractCounter):
    def __init__(self, component_config: FroniusSunspecCounterSetup, **kwargs: Any) -> None:
        self.component_config = component_config
        self.kwargs: KwargsDict = kwargs

    def initialize(self) -> None:
        self.__tcp_client: modbus.ModbusTcpClient_ = self.kwargs['client']
        self.device_config: FroniusSunspecConfiguration = self.kwargs['device_config']
        self.store = get_component_value_store(self.component_config.type, self.component_config.id)
        self.fault_state = FaultState(ComponentInfo.from_component_config(self.component_config))
        self.peak_filter = PeakFilter(ComponentType.COUNTER, self.component_config.id, self.fault_state)
        self.float_format = is_float(self.__tcp_client, self.device_config.counter_modbus_id)

    def update(self) -> None:
        if self.float_format:
            self.store.set(self._read_float())
        else:
            self.store.set(self._read_int_sf())

    def _read_float(self) -> CounterState:
        unit = self.device_config.counter_modbus_id

        # Vorzeichen des SunSpec-Registers entspricht bereits der openWB-Konvention (positiv = Bezug).
        power = self.__tcp_client.read_holding_registers(40097, ModbusDataType.FLOAT_32, unit=unit)  # W
        powers = [
            self.__tcp_client.read_holding_registers(40099, ModbusDataType.FLOAT_32, unit=unit),  # WphA
            self.__tcp_client.read_holding_registers(40101, ModbusDataType.FLOAT_32, unit=unit),  # WphB
            self.__tcp_client.read_holding_registers(40103, ModbusDataType.FLOAT_32, unit=unit),  # WphC
        ]
        currents = [
            self.__tcp_client.read_holding_registers(40073, ModbusDataType.FLOAT_32, unit=unit),  # AphA
            self.__tcp_client.read_holding_registers(40075, ModbusDataType.FLOAT_32, unit=unit),  # AphB
            self.__tcp_client.read_holding_registers(40077, ModbusDataType.FLOAT_32, unit=unit),  # AphC
        ]
        voltages = [
            self.__tcp_client.read_holding_registers(40081, ModbusDataType.FLOAT_32, unit=unit),  # PhVphA
            self.__tcp_client.read_holding_registers(40083, ModbusDataType.FLOAT_32, unit=unit),  # PhVphB
            self.__tcp_client.read_holding_registers(40085, ModbusDataType.FLOAT_32, unit=unit),  # PhVphC
        ]
        power_factors = [
            self.__tcp_client.read_holding_registers(40123, ModbusDataType.FLOAT_32, unit=unit),  # PFphA
            self.__tcp_client.read_holding_registers(40125, ModbusDataType.FLOAT_32, unit=unit),  # PFphB
            self.__tcp_client.read_holding_registers(40127, ModbusDataType.FLOAT_32, unit=unit),  # PFphC
        ]
        frequency = self.__tcp_client.read_holding_registers(40095, ModbusDataType.FLOAT_32, unit=unit)  # Hz
        exported = self.__tcp_client.read_holding_registers(40129, ModbusDataType.FLOAT_32, unit=unit)  # TotWhExp
        imported = self.__tcp_client.read_holding_registers(40137, ModbusDataType.FLOAT_32, unit=unit)  # TotWhImp

        self.peak_filter.check_values(power)
        return CounterState(
            power=power,
            powers=powers,
            currents=currents,
            voltages=voltages,
            power_factors=power_factors,
            frequency=frequency,
            imported=imported,
            exported=exported,
        )

    def _read_int_sf(self) -> CounterState:
        unit = self.device_config.counter_modbus_id

        def scaled(addresses: List[int], sf_address: int, data_type=ModbusDataType.INT_16) -> List[float]:
            scale = 10 ** self.__tcp_client.read_holding_registers(sf_address, ModbusDataType.INT_16, unit=unit)
            return [self.__tcp_client.read_holding_registers(a, data_type, unit=unit) * scale for a in addresses]

        power, *powers = scaled([40087, 40088, 40089, 40090], 40091)  # W, WphA-C, W_SF
        self.peak_filter.check_values(power)
        exported, imported = scaled([40107, 40115], 40123, ModbusDataType.UINT_32)  # TotWhExp, TotWhImp, TotWh_SF
        return CounterState(
            power=power,
            powers=powers,
            currents=scaled([40072, 40073, 40074], 40075),  # AphA-C, A_SF
            voltages=scaled([40077, 40078, 40079], 40084),  # PhVphA-C, V_SF
            power_factors=[pf / 100 for pf in scaled([40103, 40104, 40105], 40106)],  # PFphA-C in %, PF_SF
            frequency=scaled([40085], 40086)[0],  # Hz, Hz_SF
            imported=imported,
            exported=exported,
        )


component_descriptor = ComponentDescriptor(configuration_factory=FroniusSunspecCounterSetup)
