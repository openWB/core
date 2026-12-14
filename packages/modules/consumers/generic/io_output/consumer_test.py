from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from control import data
from control.consumer.usage import ConsumerUsage
from control.io_device import IoOutputRequests
from modules.common.component_state import IoState
from modules.common.configurable_consumer import SetLimitData
from modules.common.configurable_io import ConfigurableIo
from modules.consumers.generic.io_output import consumer as io_output_consumer
from modules.consumers.generic.io_output.config import IoOutput, IoOutputConfiguration
from modules.io_devices.add_on.config import AddOn
from modules.io_devices.dac import api as dac_api
from modules.io_devices.dac.config import Dac, DacConfiguration
from modules.io_devices.dimm_kit import api as dimm_kit_api
from modules.io_devices.dimm_kit.config import IoLan, IoLanConfiguration


@pytest.fixture
def system(monkeypatch) -> None:
    dac_m120t = Dac(id=2, configuration=DacConfiguration(model="M120T"))
    io_devices = {f"io{config.id}": ConfigurableIo(config=config, component_reader=Mock(), component_writer=Mock())
                  for config in [Dac(id=1), dac_m120t, IoLan(id=3), AddOn(id=4)]}
    monkeypatch.setattr(data, "data",
                        SimpleNamespace(system_data=io_devices,
                                        io_states={f"io_states{id}": object() for id in range(1, 5)}),
                        raising=False)


def create_functions(monkeypatch, io_device=1, output_type="analog", output="AO1", invert=False) -> dict:
    configurable = Mock()
    monkeypatch.setattr(io_output_consumer, "ConfigurableConsumer", configurable)
    io_output_consumer.create_consumer(IoOutput(id=7, configuration=IoOutputConfiguration(
        io_device=io_device, output_type=output_type, output=output, invert=invert)))
    return configurable.call_args.kwargs


def test_default_config():
    config = IoOutput()

    assert config.type == "io_output"
    assert config.name == "Ausgänge (I/O-Gerät)"
    assert config.vendor == "generic"
    assert config.usage == (ConsumerUsage.SUSPENDABLE_TUNABLE,
                            ConsumerUsage.SUSPENDABLE_ONOFF,
                            ConsumerUsage.CONTINUOUS)
    assert config.configuration.io_device is None
    assert config.configuration.output_type is None
    assert config.configuration.output is None
    assert config.configuration.invert is False


def test_consumer_sets_io_outputs(monkeypatch):
    assert create_functions(monkeypatch)["sets_io_outputs"] is True


@pytest.mark.parametrize(
    "power, max_power, expected",
    [
        pytest.param(0, 3000, 0, id="keine Leistung"),
        pytest.param(1500, 3000, 50, id="halbe Leistung"),
        pytest.param(3000, 3000, 100, id="maximale Leistung"),
        pytest.param(1000, 3000, 33, id="Prozent werden gerundet"),
        pytest.param(2000, 3000, 67, id="Prozent werden aufgerundet"),
        pytest.param(5000, 3000, 100, id="über der maximalen Leistung"),
        pytest.param(-100, 3000, 0, id="negative Leistung"),
        pytest.param(None, 3000, 0, id="keine Vorgabe"),
        pytest.param(1000, 0, 0, id="maximale Leistung 0"),
    ])
def test_power_to_percent(power, max_power, expected):
    assert io_output_consumer.power_to_percent(power, max_power) == expected


def test_set_power_limit_requests_percent_of_analog_output(monkeypatch, system):
    set_power_limit = create_functions(monkeypatch, io_device=2, output="AO2")["set_power_limit"]
    requests = IoOutputRequests()

    set_power_limit(1500, SetLimitData(max_power=6000, io_output_requests=requests))

    assert requests.get(2) == ({"AO2": 25}, None)
    assert requests.get(1) == (None, None)


def test_set_power_limit_zero_power_requests_zero_percent(monkeypatch, system):
    set_power_limit = create_functions(monkeypatch)["set_power_limit"]
    requests = IoOutputRequests()

    set_power_limit(0, SetLimitData(max_power=3000, io_output_requests=requests))

    assert requests.get(1) == ({"AO1": 0}, None)


def test_invert_does_not_change_analog_output(monkeypatch, system):
    set_power_limit = create_functions(monkeypatch, invert=True)["set_power_limit"]
    requests = IoOutputRequests()

    set_power_limit(1500, SetLimitData(max_power=3000, io_output_requests=requests))

    assert requests.get(1) == ({"AO1": 50}, None)


@pytest.mark.parametrize(
    "io_device, output",
    [
        pytest.param(3, "DO3", id="Dimm-Kit"),
        pytest.param(4, "LED1", id="AddOn-Platine"),
    ])
@pytest.mark.parametrize(
    "function, invert, expected",
    [
        pytest.param("switch_on", False, True, id="einschalten"),
        pytest.param("switch_off", False, False, id="ausschalten"),
        pytest.param("switch_on", True, False, id="einschalten invertiert"),
        pytest.param("switch_off", True, True, id="ausschalten invertiert"),
    ])
def test_switch_requests_state_of_digital_output(monkeypatch, system, io_device, output, function, invert, expected):
    switch = create_functions(monkeypatch, io_device, "digital", output, invert)[function]
    requests = IoOutputRequests()

    switch(requests)

    assert requests.get(io_device) == (None, {output: expected})


@pytest.mark.parametrize(
    "io_device, output_type, output, message",
    [
        pytest.param(None, "analog", "AO1", "kein I/O-Gerät", id="kein I/O-Gerät"),
        pytest.param(1, "analog", None, "kein I/O-Gerät oder kein Ausgang", id="kein Ausgang"),
        pytest.param(1, None, "AO1", "kein I/O-Gerät oder kein Ausgang", id="keine Art des Ausgangs"),
        pytest.param(1, "digital", "DO1", "Stufenlos regelbar", id="digitaler Ausgang bei stufenloser Regelung"),
        pytest.param(9, "analog", "AO1", "wurde nicht gefunden", id="I/O-Gerät existiert nicht"),
        pytest.param(1, "analog", "AO2", "AO2 ist beim I/O-Gerät", id="Ausgang existiert nicht"),
    ])
def test_set_power_limit_with_invalid_configuration_raises(monkeypatch, system, io_device, output_type, output,
                                                           message):
    set_power_limit = create_functions(monkeypatch, io_device, output_type, output)["set_power_limit"]
    requests = IoOutputRequests()

    with pytest.raises(ValueError, match=message):
        set_power_limit(1000, SetLimitData(max_power=3000, io_output_requests=requests))

    assert requests.get(1) == (None, None)


@pytest.mark.parametrize("function", ["switch_on", "switch_off"])
@pytest.mark.parametrize(
    "io_device, output_type, output, message",
    [
        pytest.param(None, "digital", "DO1", "kein I/O-Gerät", id="kein I/O-Gerät"),
        pytest.param(3, "digital", None, "kein I/O-Gerät oder kein Ausgang", id="kein Ausgang"),
        pytest.param(1, "analog", "AO1", "Schaltbar", id="analoger Ausgang bei schaltbarem Verbraucher"),
        pytest.param(9, "digital", "DO1", "wurde nicht gefunden", id="I/O-Gerät existiert nicht"),
        pytest.param(3, "digital", "DO9", "DO9 ist beim I/O-Gerät", id="Ausgang existiert nicht"),
        pytest.param(1, "digital", "DO1", "DO1 ist beim I/O-Gerät", id="Gerät ohne digitale Ausgänge"),
    ])
def test_switch_with_invalid_configuration_raises(monkeypatch, system, function, io_device, output_type, output,
                                                  message):
    switch = create_functions(monkeypatch, io_device, output_type, output)[function]
    requests = IoOutputRequests()

    with pytest.raises(ValueError, match=message):
        switch(requests)

    assert requests.get(3) == (None, None)


def test_without_requests_raises(monkeypatch, system):
    functions = create_functions(monkeypatch, 3, "digital", "DO1")

    with pytest.raises(ValueError):
        functions["switch_on"](None)
    with pytest.raises(ValueError):
        functions["switch_off"](None)
    with pytest.raises(ValueError):
        functions["set_power_limit"](1000, SetLimitData(max_power=3000))


@pytest.mark.parametrize(
    "power, full_signal_range, expected_register",
    [
        pytest.param(0, False, 100, id="0 W entspricht Live Zero (1V)"),
        pytest.param(1500, False, 550, id="halbe Leistung im Standardbereich"),
        pytest.param(3000, False, 1000, id="maximale Leistung entspricht 10V"),
        pytest.param(0, True, 0, id="0 W im vollen Bereich entspricht 0V"),
        pytest.param(1500, True, 500, id="halbe Leistung im vollen Bereich"),
    ])
def test_power_is_converted_to_register_of_dac(monkeypatch, power, full_signal_range, expected_register):
    modbus_client = MagicMock()
    modbus_client.__enter__.return_value = modbus_client
    monkeypatch.setattr(dac_api, "ModbusTcpClient_", Mock(return_value=modbus_client))
    dac = dac_api.create_io(Dac(id=1, configuration=DacConfiguration(
        host="192.168.0.10", modbus_id=3, model="N4Dac02", full_signal_range={"AO1": full_signal_range})))
    monkeypatch.setattr(data, "data", SimpleNamespace(system_data={"io1": dac}, io_states={"io_states1": object()}),
                        raising=False)
    set_power_limit = create_functions(monkeypatch)["set_power_limit"]
    requests = IoOutputRequests()

    set_power_limit(power, SetLimitData(max_power=3000, io_output_requests=requests))
    dac.write(*requests.get(1))

    assert modbus_client.write_register.call_args.args[:2] == (1, expected_register)


@pytest.mark.parametrize(
    "function, invert, state_before, expected_coils",
    [
        pytest.param("switch_on", False, {}, [False, False, True] + [False] * 5, id="einschalten"),
        pytest.param("switch_off", False, {"DO3": True, "DO5": True}, [False] * 4 + [True] + [False] * 3,
                     id="ausschalten, andere Ausgänge bleiben erhalten"),
        pytest.param("switch_on", True, {"DO3": True}, [False] * 8, id="einschalten invertiert"),
    ])
def test_switch_writes_all_outputs_of_dimm_kit_with_single_write(monkeypatch, function, invert, state_before,
                                                                 expected_coils):
    modbus_client = MagicMock()
    modbus_client.__enter__.return_value = modbus_client
    monkeypatch.setattr(dimm_kit_api, "ModbusTcpClient_", Mock(return_value=modbus_client))
    dimm_kit = dimm_kit_api.create_io(IoLan(id=3, configuration=IoLanConfiguration(host="192.168.0.10", modbus_id=3)))
    dimm_kit.io_state = IoState(digital_output={**{f"DO{pin}": False for pin in range(1, 9)}, **state_before})
    modbus_client.reset_mock()
    monkeypatch.setattr(data, "data",
                        SimpleNamespace(system_data={"io3": dimm_kit}, io_states={"io_states3": object()}),
                        raising=False)
    switch = create_functions(monkeypatch, 3, "digital", "DO3", invert)[function]
    requests = IoOutputRequests()

    switch(requests)
    dimm_kit.write(*requests.get(3))

    modbus_client.write_coils.assert_called_once_with(0x10, expected_coils, unit=3)
