from unittest.mock import MagicMock, Mock

import pytest

from dataclass_utils import asdict
from modules.common.component_state import IoState
from modules.io_devices.dac import api
from modules.io_devices.dac.config import Dac, DacConfiguration, init_output


def create_config(model: str = "N4Dac02", host: str = "192.168.0.10", full_signal_range=None, **kwargs) -> Dac:
    return Dac(id=4,
               configuration=DacConfiguration(host=host, modbus_id=3, model=model, full_signal_range=full_signal_range),
               **kwargs)


@pytest.fixture
def client(monkeypatch) -> MagicMock:
    mock = MagicMock()
    mock.__enter__.return_value = mock
    monkeypatch.setattr(api, "ModbusTcpClient_", Mock(return_value=mock))
    return mock


@pytest.mark.parametrize(
    "model, expected_outputs",
    [
        pytest.param("N4Dac02", ["AO1"], id="N4Dac02"),
        pytest.param("DA02", ["AO1"], id="DA02"),
        pytest.param("M120T", ["AO1", "AO2"], id="M120T"),
        pytest.param("AA02B", ["AO1"], id="AA02B"),
    ])
def test_outputs_are_derived_from_model(model, expected_outputs):
    config = create_config(model)

    assert list(config.output["analog"]) == expected_outputs
    assert config.output["digital"] == {}
    assert config.input == {"analog": {}, "digital": {}}


def test_default_config_has_output():
    # ohne Ausgang würde beim Anlegen keine Schreib-Berechtigung vergeben
    assert Dac().output["analog"] == {"AO1": 0}


def test_signal_range_defaults_to_standard_range_per_output():
    assert create_config("M120T").configuration.full_signal_range == {"AO1": False, "AO2": False}


def test_signal_range_is_derived_from_model_and_keeps_settings():
    config = create_config("M120T", full_signal_range={"AO1": True, "AO3": True})

    assert config.configuration.full_signal_range == {"AO1": True, "AO2": False}


def test_read_converts_registers_to_percent(client):
    client.read_holding_registers.return_value = 500
    io = api.create_io(create_config("N4Dac02", full_signal_range={"AO1": True}))

    io.read()

    client.read_holding_registers.assert_called_once()
    assert client.read_holding_registers.call_args.args[0] == 1
    assert client.read_holding_registers.call_args.kwargs == {"unit": 3}
    assert io.io_state.analog_output == {"AO1": 50}


def test_read_uses_signal_range_per_output(client):
    client.read_holding_registers.side_effect = [410, 410]
    io = api.create_io(create_config("M120T", full_signal_range={"AO1": False, "AO2": True}))

    io.read()

    assert [c.args[0] for c in client.read_holding_registers.call_args_list] == [0, 1]
    assert io.io_state.analog_output == {"AO1": 0, "AO2": 10}


def test_read_multiple_outputs(client):
    client.read_holding_registers.side_effect = [410, 4095]
    io = api.create_io(create_config("M120T"))

    io.read()

    assert io.io_state.analog_output == {"AO1": 0, "AO2": 100}


def test_write_converts_percent_to_register(client):
    io = api.create_io(create_config("DA02", full_signal_range={"AO1": True}))

    io.write({"AO1": 50}, None)

    client.write_register.assert_called_once()
    assert client.write_register.call_args.args[:2] == (500, 2000)
    assert client.write_register.call_args.kwargs == {"unit": 3}


@pytest.mark.parametrize(
    "full_signal_range, percent, expected_register",
    [
        pytest.param(False, 0, 100, id="Standard: 0% entspricht 1V"),
        pytest.param(True, 0, 0, id="komplett: 0% entspricht 0V"),
        pytest.param(False, 100, 1000, id="Standard: 100%"),
        pytest.param(True, 100, 1000, id="komplett: 100%"),
    ])
def test_write_uses_signal_range_of_output(client, full_signal_range, percent, expected_register):
    io = api.create_io(create_config("N4Dac02", full_signal_range={"AO1": full_signal_range}))

    io.write({"AO1": percent}, None)

    assert client.write_register.call_args.args[:2] == (1, expected_register)


def test_write_uses_signal_range_per_output(client):
    io = api.create_io(create_config("M120T", full_signal_range={"AO1": True, "AO2": False}))

    io.write({"AO1": 0, "AO2": 0}, None)

    assert [c.args[:2] for c in client.write_register.call_args_list] == [(0, 0), (1, 410)]


def test_write_only_requested_output(client):
    io = api.create_io(create_config("M120T"))

    io.write({"AO2": 100}, None)

    assert [c.args[:2] for c in client.write_register.call_args_list] == [(1, 4095)]


def test_write_skips_unchanged_output(client):
    io = api.create_io(create_config("N4Dac02"))
    io.io_state = IoState(analog_output={"AO1": 40})

    io.write({"AO1": 40}, None)

    client.write_register.assert_not_called()


def test_write_manual_output_is_rounded_and_limited(client):
    io = api.create_io(create_config("N4Dac02", full_signal_range={"AO1": True}))
    io.set_manual = {"analog_output": {"AO1": 250.4}, "digital_output": {}}

    io.write(None, None)

    assert client.write_register.call_args.args[:2] == (1, 1000)


def test_write_unknown_output_is_not_written(client):
    io = api.create_io(create_config("N4Dac02"))

    io.write({"AO2": 50}, None)

    client.write_register.assert_not_called()


def test_without_host_nothing_is_written(client):
    io = api.create_io(create_config(host=None))

    io.write({"AO1": 50}, None)
    io.read()

    api.ModbusTcpClient_.assert_not_called()
    client.write_register.assert_not_called()


def config_publishes(mock_pub: Mock) -> list:
    return [c for c in mock_pub.pub.call_args_list if c.args[0].endswith("/config")]


def test_outputs_matching_model_are_not_published(client, mock_pub):
    api.create_io(create_config("M120T"))

    assert config_publishes(mock_pub) == []


def test_outputs_not_matching_model_are_corrected_and_published(client, mock_pub):
    config = create_config("M120T", output=init_output("N4Dac02"))

    io = api.create_io(config)

    assert list(io.config.output["analog"]) == ["AO1", "AO2"]
    published = config_publishes(mock_pub)
    assert len(published) == 1
    topic, payload = published[0].args
    assert topic == "openWB/set/system/io/4/config"
    assert payload == asdict(config)
    assert list(payload["output"]["analog"]) == ["AO1", "AO2"]
    assert payload["configuration"]["model"] == "M120T"
    assert payload["configuration"]["full_signal_range"] == {"AO1": False, "AO2": False}


def test_model_change_keeps_signal_range_of_remaining_outputs(client, mock_pub):
    config = create_config("N4Dac02", full_signal_range={"AO1": True}, output=init_output("N4Dac02"))
    config.configuration.model = "M120T"

    io = api.create_io(config)

    assert io.config.configuration.full_signal_range == {"AO1": True, "AO2": False}
    assert config_publishes(mock_pub)[0].args[1]["configuration"]["full_signal_range"] == {"AO1": True, "AO2": False}


def test_unknown_model_does_not_publish_config(client, mock_pub):
    api.create_io(create_config("unbekannt", output=init_output("N4Dac02")))

    assert config_publishes(mock_pub) == []
