from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from pymodbus.exceptions import ConnectionException, ModbusIOException

from modules.common.fault_state import ComponentInfo, FaultState
from modules.common.fault_state_level import FaultStateLevel
from modules.devices.sma.sma_sunny_boy import device
from modules.devices.sma.sma_sunny_boy.config import SmaSunnyBoy
from modules.devices.sma.sma_sunny_boy.inverter import SmaSunnyBoyInverter


@pytest.mark.parametrize("failure_at_connect", [True, False])
def test_connection_failure_warns_for_inverter_but_not_battery(monkeypatch, failure_at_connect):
    client = MagicMock()
    monkeypatch.setattr(device, "ModbusTcpClient_", lambda *args: client)
    monkeypatch.setattr(FaultState, "store_error", lambda self: None)
    inverter = SmaSunnyBoyInverter.__new__(SmaSunnyBoyInverter)
    inverter.fault_state = FaultState(ComponentInfo(1, "PV", "inverter"))
    inverter.store = Mock()
    inverter.initialized = True
    inverter.tcp_client = client
    client.__enter__.side_effect = ConnectionException("offline") if failure_at_connect else None
    inverter._read_values = Mock(side_effect=None if failure_at_connect else ModbusIOException("timeout"))
    battery = SimpleNamespace(fault_state=FaultState(ComponentInfo(2, "Batterie", "bat")), initialized=True,
                              update=Mock(side_effect=ConnectionException("offline")))
    sma = device.create_device(SmaSunnyBoy())
    sma.components = {"component1": inverter, "component2": battery}

    sma.update()

    assert inverter.fault_state.fault_state == FaultStateLevel.WARNING
    assert "0 W" in inverter.fault_state.fault_str
    state = inverter.store.set.call_args.args[0]
    assert state.power == 0 and state.dc_power == 0 and state.exported is None
    assert battery.fault_state.fault_state == FaultStateLevel.ERROR
    if not failure_at_connect:
        client.__exit__.assert_called_once()

    client.__enter__.side_effect = None
    inverter._read_values.side_effect = None
    battery.update.side_effect = None
    sma.update()
    assert inverter.fault_state.fault_state == FaultStateLevel.NO_ERROR
    assert battery.fault_state.fault_state == FaultStateLevel.NO_ERROR


def test_inverter_propagates_other_errors():
    inverter = SmaSunnyBoyInverter.__new__(SmaSunnyBoyInverter)
    inverter.tcp_client = MagicMock()
    inverter._read_values = Mock(side_effect=ValueError("invalid data"))
    with pytest.raises(ValueError, match="invalid data"):
        inverter.update()
