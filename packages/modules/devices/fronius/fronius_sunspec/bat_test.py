from types import SimpleNamespace
from unittest.mock import Mock

from modules.devices.fronius.fronius_sunspec import bat
from modules.devices.fronius.fronius_sunspec.config import FroniusSunspecBatSetup


class FakeClient:
    def __init__(self, registers):
        self.registers = registers
        self.writes = []

    def read_holding_registers(self, address, data_type, unit):
        return self.registers.get(address, 0)

    def write_register(self, address, value, data_type, unit):
        self.writes.append((address, value))


def test_charge_with_negative_discharge_limit(monkeypatch):
    monkeypatch.setattr(bat, "get_component_value_store", Mock())
    # N = 4 MPPT-Kanäle, WChaMax 10 kW, InOutWRte_SF -2
    client = FakeClient({40272: 4, 40356: 10000, 40379: -2})
    component = bat.FroniusSunspecBat(FroniusSunspecBatSetup(), device_id=0, client=client)
    component.initialize()

    component.set_power_limit(SimpleNamespace(power_limit=2500))

    assert client.writes == [
        (40371, 1),  # ChaGriSet
        (40359, bat.STOR_CTL_MOD_DISCHARGE),  # StorCtl_Mod
        (40366, -2500),  # OutWRte: -25 %
    ]
