#!/usr/bin/env python3
from enum import IntEnum
from typing import Any, TypedDict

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


class FloatRegister(IntEnum):
    CURRENTS = 40073
    VOLTAGES = 40081
    FREQUENCY = 40095
    POWER = 40097
    POWERS = 40099
    POWER_FACTORS = 40123
    EXPORTED = 40129
    IMPORTED = 40137


class IntSfRegister(IntEnum):
    CURRENTS = 40072
    CURRENTS_SCALE = 40075
    VOLTAGES = 40077
    VOLTAGES_SCALE = 40084
    FREQUENCY = 40085
    FREQUENCY_SCALE = 40086
    POWER = 40087
    POWERS = 40088
    POWER_SCALE = 40091
    POWER_FACTORS = 40103
    POWER_FACTORS_SCALE = 40106
    EXPORTED = 40107
    IMPORTED = 40115
    ENERGY_SCALE = 40123


class FroniusSunspecCounter(AbstractCounter):
    FLOAT_MAPPING = (
        (FloatRegister.CURRENTS, [ModbusDataType.FLOAT_32]*3),
        (FloatRegister.VOLTAGES, [ModbusDataType.FLOAT_32]*3),
        (FloatRegister.FREQUENCY, ModbusDataType.FLOAT_32),
        (FloatRegister.POWER, ModbusDataType.FLOAT_32),
        (FloatRegister.POWERS, [ModbusDataType.FLOAT_32]*3),
        (FloatRegister.POWER_FACTORS, [ModbusDataType.FLOAT_32]*3),
        (FloatRegister.EXPORTED, ModbusDataType.FLOAT_32),
        (FloatRegister.IMPORTED, ModbusDataType.FLOAT_32),
    )
    INT_SF_MAPPING = (
        (IntSfRegister.CURRENTS, [ModbusDataType.INT_16]*3),
        (IntSfRegister.CURRENTS_SCALE, ModbusDataType.INT_16),
        (IntSfRegister.VOLTAGES, [ModbusDataType.INT_16]*3),
        (IntSfRegister.VOLTAGES_SCALE, ModbusDataType.INT_16),
        (IntSfRegister.FREQUENCY, ModbusDataType.INT_16),
        (IntSfRegister.FREQUENCY_SCALE, ModbusDataType.INT_16),
        (IntSfRegister.POWER, ModbusDataType.INT_16),
        (IntSfRegister.POWERS, [ModbusDataType.INT_16]*3),
        (IntSfRegister.POWER_SCALE, ModbusDataType.INT_16),
        (IntSfRegister.POWER_FACTORS, [ModbusDataType.INT_16]*3),
        (IntSfRegister.POWER_FACTORS_SCALE, ModbusDataType.INT_16),
        (IntSfRegister.EXPORTED, ModbusDataType.UINT_32),
        (IntSfRegister.IMPORTED, ModbusDataType.UINT_32),
        (IntSfRegister.ENERGY_SCALE, ModbusDataType.INT_16),
    )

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
        unit = self.device_config.counter_modbus_id

        if self.float_format:
            resp = self.__tcp_client.read_holding_registers_bulk(
                FloatRegister.CURRENTS, 66, mapping=self.FLOAT_MAPPING, unit=unit)
            power = resp[FloatRegister.POWER]
            powers = resp[FloatRegister.POWERS]
            currents = resp[FloatRegister.CURRENTS]
            voltages = resp[FloatRegister.VOLTAGES]
            power_factors = resp[FloatRegister.POWER_FACTORS]
            frequency = resp[FloatRegister.FREQUENCY]
            exported = resp[FloatRegister.EXPORTED]
            imported = resp[FloatRegister.IMPORTED]
        else:
            resp = self.__tcp_client.read_holding_registers_bulk(
                IntSfRegister.CURRENTS, 52, mapping=self.INT_SF_MAPPING, unit=unit)
            power_scale = 10 ** resp[IntSfRegister.POWER_SCALE]
            current_scale = 10 ** resp[IntSfRegister.CURRENTS_SCALE]
            voltage_scale = 10 ** resp[IntSfRegister.VOLTAGES_SCALE]
            power_factor_scale = 10 ** resp[IntSfRegister.POWER_FACTORS_SCALE]
            energy_scale = 10 ** resp[IntSfRegister.ENERGY_SCALE]
            power = resp[IntSfRegister.POWER] * power_scale
            powers = [p * power_scale for p in resp[IntSfRegister.POWERS]]
            currents = [a * current_scale for a in resp[IntSfRegister.CURRENTS]]
            voltages = [v * voltage_scale for v in resp[IntSfRegister.VOLTAGES]]
            # PF in Prozent
            power_factors = [pf * power_factor_scale / 100 for pf in resp[IntSfRegister.POWER_FACTORS]]
            frequency = resp[IntSfRegister.FREQUENCY] * 10 ** resp[IntSfRegister.FREQUENCY_SCALE]
            exported = resp[IntSfRegister.EXPORTED] * energy_scale
            imported = resp[IntSfRegister.IMPORTED] * energy_scale

        self.peak_filter.check_values(power)
        self.store.set(CounterState(
            power=power,
            powers=powers,
            currents=currents,
            voltages=voltages,
            power_factors=power_factors,
            frequency=frequency,
            imported=imported,
            exported=exported,
        ))


component_descriptor = ComponentDescriptor(configuration_factory=FroniusSunspecCounterSetup)
