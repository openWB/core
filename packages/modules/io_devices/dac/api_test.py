from unittest.mock import MagicMock, Mock

import pytest

from modules.common.modbus import ModbusDataType
from modules.io_devices.dac import api
from modules.io_devices.dac.config import Dac, DacConfiguration


def create_config(model: str = "N4Dac02", host: str = "192.168.0.10", full_signal_range=None) -> Dac:
    return Dac(id=4, configuration=DacConfiguration(host=host, modbus_id=3, model=model,
                                                    full_signal_range=full_signal_range))


@pytest.fixture
def client(monkeypatch) -> MagicMock:
    mock = MagicMock()
    mock.__enter__.return_value = mock
    monkeypatch.setattr(api, "ModbusTcpClient_", Mock(return_value=mock))
    return mock


def test_default_config():
    config = Dac()

    assert config.name == "Digital-Analog-Wandler (DAC)"
    assert config.type == "dac"
    assert config.configuration.model == "N4Dac02"
    # ohne Ausgang würde beim Anlegen keine Schreib-Berechtigung vergeben
    assert config.output == {"analog": {"AO1": 0}, "digital": {}}
    assert config.input == {"analog": {}, "digital": {}}
    assert config.configuration.full_signal_range == {"AO1": False}


@pytest.mark.parametrize("model", ["N4Dac02", "DA02", "AA02B"])
def test_outputs_are_derived_from_model(model):
    config = create_config(model)

    assert config.output == {"analog": {"AO1": 0}, "digital": {}}
    assert config.input == {"analog": {}, "digital": {}}


def test_device_descriptor_creates_dac():
    assert isinstance(api.device_descriptor.configuration_factory(), Dac)


def test_client_is_created_with_configured_host_and_port(client):
    api.create_io(Dac(configuration=DacConfiguration(host="192.168.0.20", port=1502)))

    api.ModbusTcpClient_.assert_called_once_with("192.168.0.20", 1502)


@pytest.mark.parametrize(
    "model, full_signal_range, percent, expected",
    [
        pytest.param("N4Dac02", True, 50, (1, 500, ModbusDataType.INT_16), id="N4Dac02 komplett 50%"),
        pytest.param("N4Dac02", False, 0, (1, 100, ModbusDataType.INT_16), id="N4Dac02 Standard 0%"),
        pytest.param("DA02", True, 50, (500, 2000, ModbusDataType.INT_16), id="DA02 komplett 50%"),
        pytest.param("AA02B", False, 0, (500, 819, ModbusDataType.INT_16), id="AA02B Standard 0% (4mA)"),
        pytest.param("AA02B", True, 100, (500, 4095, ModbusDataType.INT_16), id="AA02B komplett 100% (20mA)"),
    ])
def test_write_percent_to_register_of_model(client, model, full_signal_range, percent, expected):
    io = api.create_io(create_config(model, full_signal_range={"AO1": full_signal_range}))

    io.write({"AO1": percent}, None)

    assert client.write_register.call_args.args[:3] == expected
    assert client.write_register.call_args.kwargs == {"unit": 3}


@pytest.mark.parametrize(
    "model, full_signal_range, register, expected",
    [
        pytest.param("N4Dac02", True, 500, 50, id="N4Dac02 komplett"),
        pytest.param("DA02", False, 400, 0, id="DA02 Standard Live Zero"),
        pytest.param("AA02B", False, 4095, 100, id="AA02B Standard Maximum"),
    ])
def test_read_register_of_model_as_percent(client, model, full_signal_range, register, expected):
    client.read_holding_registers.return_value = register
    io = api.create_io(create_config(model, full_signal_range={"AO1": full_signal_range}))

    io.read()

    assert io.io_state.analog_output == {"AO1": expected}
    assert io.io_state.digital_output is None
