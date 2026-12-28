import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from control import data
from control.bat import Bat
from helpermodules.measurement_logging.process_log_calculation import CalculationType, process_entry
from helpermodules.subdata import SubData
from modules.common.modbus import Endian, ModbusDataType
from modules.common.simcount import _simcount
from modules.common.utils import peak_filter
from modules.devices.generic.modbus.bat import GenericModbusBat
from modules.devices.generic.modbus.config import (
    GenericModbusBatConfiguration, GenericModbusBatSetup, GenericModbusConfiguration, RegisterConfig,
)


# Override the parent fixtures to exercise the real SimCounter and PeakFilter.
@pytest.fixture(autouse=True)
def mock_simcount(monkeypatch):
    clock = Mock()
    monkeypatch.setattr(_simcount, "time", clock)
    return clock


@pytest.fixture(autouse=True)
def mock_peak_filter(monkeypatch):
    monkeypatch.setattr(peak_filter, "data", data)
    battery = Bat(7)
    battery.data.config.max_power = 3500
    battery.data.get.imported = 1234.5
    battery.data.get.exported = 678.25
    general = SimpleNamespace(data=SimpleNamespace(control_interval=10))
    monkeypatch.setattr(data, "data", SimpleNamespace(bat_data={"bat7": battery}, general_data=general), raising=False)


def _battery(registers, **energy_registers):
    def read_input_registers(address, data_type, *, unit, byteorder, wordorder):
        assert (unit, byteorder, wordorder) == (2, Endian.Big, Endian.Big)
        return registers[address, data_type]

    config = GenericModbusBatConfiguration(
        modbus_id=2,
        power=RegisterConfig(10008, "INT_32", -1),
        soc=RegisterConfig(10014, "UINT_16"),
        **energy_registers,
    )
    battery = GenericModbusBat(
        GenericModbusBatSetup(id=7, configuration=config),
        device_id=4,
        client=SimpleNamespace(read_input_registers=read_input_registers),
        device_configuration=GenericModbusConfiguration(byteorder=Endian.Big, wordorder=Endian.Big),
    )
    battery.initialize()
    battery.store = Mock()
    return battery


@pytest.mark.parametrize("power, imported, exported", [(600, 50, 0), (-600, 0, 50)])
def test_five_minute_energy_without_meter_registers(mock_simcount, power, imported, exported):
    battery = _battery({(10008, ModbusDataType.INT_32): -power, (10014, ModbusDataType.UINT_16): 57})

    for seconds in range(0, 301, 10):
        mock_simcount.time.return_value = seconds
        battery.update()
        state = battery.store.set.call_args.args[0]
        assert (state.power, state.soc) == (power, 57)
        assert state.imported == pytest.approx(1234.5 + imported * seconds / 300)
        assert state.exported == pytest.approx(678.25 + exported * seconds / 300)
    assert battery.power_limit_controllable() is False

    def entry(timestamp, imported, exported):
        return {"timestamp": timestamp, "bat": {"all": {"imported": imported, "exported": exported}}}

    start = entry(0, 1234.5, 678.25)
    end = entry(300, state.imported, state.exported)
    logged = process_entry(start, end, CalculationType.ALL)["bat"]["all"]
    assert logged["power_average"] == pytest.approx(power)
    assert (logged["energy_imported"], logged["energy_exported"]) == pytest.approx((imported, exported))


@pytest.mark.parametrize("restart, expected", [(710, 1239.5), (110, 1237), (100, 1237)])
def test_restart_restores_simulation(mock_simcount, mock_pub, restart, expected):
    registers = {(10008, ModbusDataType.INT_32): -900, (10014, ModbusDataType.UINT_16): 57}
    battery = _battery(registers)
    mock_simcount.time.side_effect = [100, 110, restart, restart + 10]
    battery.update()
    battery.update()
    topic, payload = mock_pub.pub.call_args.args
    assert topic == "openWB/set/system/device/4/component/7/simulation"
    assert payload["imported"] == pytest.approx(1237)

    # Deliver the retained state to a fresh component, as on startup.
    restarted = _battery(registers)
    devices = {"device4": SimpleNamespace(components={"component7": restarted})}
    message = SimpleNamespace(topic=topic.replace("/set/", "/"), payload=json.dumps(payload).encode(), retain=True)
    SubData.process_system_topic(Mock(), Mock(), devices, message)
    # A long gap counts for one control interval. A non-positive gap adds no energy.
    restarted.update()
    state = restarted.store.set.call_args.args[0]
    assert (state.imported, state.exported) == pytest.approx((expected, 678.25))

    # A linear change from +900 to -900 W adds 0.625 Wh to each direction.
    registers[10008, ModbusDataType.INT_32] = 900
    restarted.update()
    state = restarted.store.set.call_args.args[0]
    assert (state.imported, state.exported) == pytest.approx((expected + 0.625, 678.875))


def test_configured_energy_registers_take_precedence(mock_pub):
    registers = {(10008, ModbusDataType.INT_32): -600, (10014, ModbusDataType.UINT_16): 57,
                 (20000, ModbusDataType.UINT_32): 4200, (20002, ModbusDataType.UINT_32): 3100}
    battery = _battery(registers, imported=RegisterConfig(20000, "UINT_32"), exported=RegisterConfig(20002, "UINT_32"))
    battery.update()  # The peak filter needs an initial reading.
    registers[20000, ModbusDataType.UINT_32] += 2
    battery.update()

    state = battery.store.set.call_args.args[0]
    assert (state.imported, state.exported) == (4202, 3100)
    mock_pub.pub.assert_not_called()
