from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from control import data
from control.consumer.usage import ConsumerUsage
from control.io_device import IoOutputRequests
from modules.common.configurable_consumer import SetLimitData
from modules.common.configurable_io import ConfigurableIo
from modules.consumers.generic.analog_io import consumer as analog_io_consumer
from modules.consumers.generic.analog_io.config import AnalogIo, AnalogIoConfiguration
from modules.io_devices.dac import api as dac_api
from modules.io_devices.dac.config import Dac, DacConfiguration


@pytest.fixture
def system(monkeypatch) -> None:
    io_devices = {f"io{id}": ConfigurableIo(config=Dac(id=id, configuration=configuration),
                                            component_reader=Mock(), component_writer=Mock())
                  for id, configuration in [(1, None), (2, None)]}
    io_devices["io2"].config.output = {"analog": {"AO1": 0, "AO2": 0}, "digital": {}}
    monkeypatch.setattr(data, "data",
                        SimpleNamespace(system_data=io_devices,
                                        io_states={"io_states1": object(), "io_states2": object()}),
                        raising=False)


def create_set_power_limit(monkeypatch, io_device=1, analog_output="AO1"):
    configurable = Mock()
    monkeypatch.setattr(analog_io_consumer, "ConfigurableConsumer", configurable)
    analog_io_consumer.create_consumer(AnalogIo(id=7, configuration=AnalogIoConfiguration(
        io_device=io_device, analog_output=analog_output)))
    return configurable.call_args.kwargs


def test_default_config():
    config = AnalogIo()

    assert config.type == "analog_io"
    assert config.vendor == "generic"
    assert config.usage == (ConsumerUsage.SUSPENDABLE_TUNABLE,)
    assert config.configuration.io_device is None
    assert config.configuration.analog_output is None


def test_consumer_sets_io_outputs(monkeypatch):
    kwargs = create_set_power_limit(monkeypatch)

    assert kwargs["sets_io_outputs"] is True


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
    assert analog_io_consumer.power_to_percent(power, max_power) == expected


def test_set_power_limit_requests_percent_of_output(monkeypatch, system):
    set_power_limit = create_set_power_limit(monkeypatch, io_device=2, analog_output="AO2")["set_power_limit"]
    requests = IoOutputRequests()

    set_power_limit(1500, SetLimitData(max_power=6000, io_output_requests=requests))

    assert requests.get(2) == ({"AO2": 25}, None)
    assert requests.get(1) == (None, None)


def test_set_power_limit_zero_power_requests_zero_percent(monkeypatch, system):
    set_power_limit = create_set_power_limit(monkeypatch)["set_power_limit"]
    requests = IoOutputRequests()

    set_power_limit(0, SetLimitData(max_power=3000, io_output_requests=requests))

    assert requests.get(1) == ({"AO1": 0}, None)


@pytest.mark.parametrize(
    "io_device, analog_output, message",
    [
        pytest.param(None, "AO1", "kein I/O-Gerät", id="kein I/O-Gerät"),
        pytest.param(1, None, "kein I/O-Gerät oder kein Ausgang", id="kein Ausgang"),
        pytest.param(9, "AO1", "wurde nicht gefunden", id="I/O-Gerät existiert nicht"),
        pytest.param(1, "AO2", "AO2 ist beim I/O-Gerät", id="Ausgang existiert nicht"),
    ])
def test_set_power_limit_with_invalid_configuration_raises(monkeypatch, system, io_device, analog_output, message):
    set_power_limit = create_set_power_limit(monkeypatch, io_device, analog_output)["set_power_limit"]
    requests = IoOutputRequests()

    with pytest.raises(ValueError, match=message):
        set_power_limit(1000, SetLimitData(max_power=3000, io_output_requests=requests))

    assert requests.get(1) == (None, None)


def test_set_power_limit_without_requests_raises(monkeypatch, system):
    set_power_limit = create_set_power_limit(monkeypatch)["set_power_limit"]

    with pytest.raises(ValueError):
        set_power_limit(1000, SetLimitData(max_power=3000))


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
    set_power_limit = create_set_power_limit(monkeypatch)["set_power_limit"]
    requests = IoOutputRequests()

    set_power_limit(power, SetLimitData(max_power=3000, io_output_requests=requests))
    dac.write(*requests.get(1))

    assert modbus_client.write_register.call_args.args[:2] == (1, expected_register)
