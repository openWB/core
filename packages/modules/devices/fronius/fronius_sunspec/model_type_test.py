from unittest.mock import Mock

import pytest

from modules.devices.fronius.fronius_sunspec import bat, counter
from modules.devices.fronius.fronius_sunspec.config import (
    FroniusSunspecBatSetup, FroniusSunspecConfiguration, FroniusSunspecCounterSetup)


class FakeClient:
    def __init__(self, registers):
        self.registers = registers

    def read_holding_registers(self, address, data_type, unit):
        return self.registers.get(address, 0)

    def read_holding_registers_bulk(self, start_address, count, mapping, unit):
        result = {}
        for address, data_type in mapping:
            types = data_type if isinstance(data_type, list) else [data_type]
            values, end = [], address
            for t in types:
                values.append(self.registers.get(end, 0))
                end += t.bits // 16
            assert start_address <= address and end <= start_address + count
            result[address] = values if isinstance(data_type, list) else values[0]
        return result


@pytest.mark.parametrize("model_id, register_offset", [(113, 0), (103, -10)])
def test_bat_soc(monkeypatch, model_id, register_offset):
    store = Mock()
    monkeypatch.setattr(bat, "get_component_value_store", Mock(return_value=store))
    # Modellkennung, N = 4 MPPT-Kanäle, ChaState 55,00 % mit ChaState_SF -2
    client = FakeClient({40069: model_id, 40271 + register_offset: 4,
                         40361 + register_offset: 5500, 40375 + register_offset: -2})
    component = bat.FroniusSunspecBat(FroniusSunspecBatSetup(), device_id=0, client=client)
    component.initialize()

    component.update()

    assert store.set.call_args[0][0].soc == pytest.approx(55.0)


def test_counter_int_sf(monkeypatch):
    store = Mock()
    monkeypatch.setattr(counter, "get_component_value_store", Mock(return_value=store))
    # Werte von einem GEN24 mit "int + SF" (Modell 203)
    client = FakeClient({40069: 203, 40087: 4077, 40091: -1, 40072: 319, 40075: -2, 40103: 29, 40106: 0,
                         40107: 47198, 40115: 12931, 40123: 2})
    component = counter.FroniusSunspecCounter(FroniusSunspecCounterSetup(), device_id=0, client=client,
                                              device_config=FroniusSunspecConfiguration())
    component.initialize()

    component.update()

    state = store.set.call_args[0][0]
    assert state.power == pytest.approx(407.7)
    assert state.currents[0] == pytest.approx(3.19)
    assert state.power_factors[0] == pytest.approx(0.29)
    assert (state.exported, state.imported) == (4719800, 1293100)
