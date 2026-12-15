from unittest.mock import MagicMock, Mock

import pytest

from dataclass_utils import asdict
from modules.common.component_state import IoState
from modules.common.modbus import ModbusDataType
from modules.io_devices.dac import api
from modules.io_devices.dac import config as dac_config
from modules.io_devices.dac import model as dac_model
from modules.io_devices.dac.config import Dac, DacConfiguration, init_output
from modules.io_devices.dac.model import SignalType, analog_output, model_dict


def create_config(model: str = "N4Dac02", host: str = "192.168.0.10", full_signal_range=None, **kwargs) -> Dac:
    return Dac(id=4,
               configuration=DacConfiguration(host=host, modbus_id=3, model=model, full_signal_range=full_signal_range),
               **kwargs)


@pytest.fixture
def client(monkeypatch) -> MagicMock:
    mock = MagicMock()
    mock.__enter__.return_value = mock
    mock.read_coils.return_value = [False] * 4
    monkeypatch.setattr(api, "ModbusTcpClient_", Mock(return_value=mock))
    return mock


M120T_DIGITAL_OUTPUTS = ["DO1", "DO2", "DO3", "DO4"]


@pytest.mark.parametrize(
    "model, analog_outputs, digital_outputs",
    [
        pytest.param("N4Dac02", ["AO1"], [], id="N4Dac02"),
        pytest.param("DA02", ["AO1"], [], id="DA02"),
        pytest.param("M120T", ["AO1", "AO2"], M120T_DIGITAL_OUTPUTS, id="M120T"),
        pytest.param("AA02B", ["AO1"], [], id="AA02B"),
    ])
def test_outputs_are_derived_from_model(model, analog_outputs, digital_outputs):
    config = create_config(model)

    assert list(config.output["analog"]) == analog_outputs
    assert list(config.output["digital"]) == digital_outputs


def test_initial_values_of_outputs():
    config = create_config("M120T")

    assert config.output == {"analog": {"AO1": 0, "AO2": 0}, "digital": {pin: False for pin in M120T_DIGITAL_OUTPUTS}}


@pytest.mark.parametrize("model", ["N4Dac02", "DA02", "M120T", "AA02B"])
def test_models_have_no_inputs(model):
    assert create_config(model).input == {"analog": {}, "digital": {}}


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

def test_read_multiple_outputs(client):
    client.read_holding_registers.side_effect = [410, 4095]
    io = api.create_io(create_config("M120T"))

    io.read()

    assert io.io_state.analog_output == {"AO1": 0, "AO2": 100}


def test_read_digital_outputs(client):
    client.read_holding_registers.return_value = 0
    client.read_coils.return_value = [True, False, True, False]
    io = api.create_io(create_config("M120T"))

    io.read()

    client.read_coils.assert_called_once_with(0, 4, unit=3)
    assert io.io_state.digital_output == {"DO1": True, "DO2": False, "DO3": True, "DO4": False}


@pytest.mark.parametrize("model", ["N4Dac02", "DA02", "AA02B"])
def test_read_models_without_digital_outputs(client, model):
    client.read_holding_registers.return_value = 0
    io = api.create_io(create_config(model))

    io.read()

    client.read_coils.assert_not_called()
    assert io.io_state.digital_output is None


def test_read_reports_no_inputs(client):
    client.read_holding_registers.return_value = 0
    io = api.create_io(create_config("M120T"))

    io.read()

    assert io.io_state.analog_input is None
    assert io.io_state.digital_input is None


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
    io.write(None, {"DO1": True})

    client.write_register.assert_not_called()
    client.write_single_coil.assert_not_called()


@pytest.mark.parametrize("output, address", [("DO1", 0), ("DO2", 1), ("DO3", 2), ("DO4", 3)])
@pytest.mark.parametrize("value", [True, False])
def test_write_digital_output_with_single_coil(client, output, address, value):
    io = api.create_io(create_config("M120T"))
    io.io_state = IoState(digital_output={pin: not value for pin in M120T_DIGITAL_OUTPUTS})

    io.write(None, {output: value})

    client.write_single_coil.assert_called_once_with(address, value, unit=3)
    client.write_register.assert_not_called()


def test_write_only_changed_digital_outputs(client):
    io = api.create_io(create_config("M120T"))
    io.io_state = IoState(digital_output={"DO1": True, "DO2": False, "DO3": False, "DO4": False})

    io.write(None, {"DO1": True, "DO2": True, "DO3": False})

    client.write_single_coil.assert_called_once_with(1, True, unit=3)


def test_write_analog_and_digital_outputs(client):
    io = api.create_io(create_config("M120T", full_signal_range={"AO1": True}))
    io.io_state = IoState(analog_output={"AO1": 0}, digital_output={"DO4": False})

    io.write({"AO1": 100}, {"DO4": True})

    assert client.write_register.call_args.args[:2] == (0, 4095)
    client.write_single_coil.assert_called_once_with(3, True, unit=3)


def test_write_manual_digital_output(client):
    io = api.create_io(create_config("M120T"))
    io.io_state = IoState(digital_output={"DO2": False})
    io.set_manual = {"analog_output": {}, "digital_output": {"DO2": True}}

    io.write(None, None)

    client.write_single_coil.assert_called_once_with(1, True, unit=3)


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
    assert list(io.config.output["digital"]) == M120T_DIGITAL_OUTPUTS
    published = config_publishes(mock_pub)
    assert len(published) == 1
    topic, payload = published[0].args
    assert topic == "openWB/set/system/io/4/config"
    assert payload == asdict(config)
    assert list(payload["output"]["analog"]) == ["AO1", "AO2"]
    assert list(payload["output"]["digital"]) == M120T_DIGITAL_OUTPUTS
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


# Gerät mit analogen Ausgängen unterschiedlichen Typs, Registerbereichs und Datentyps
MIXED_MODEL = model_dict("Gemischt", {"AO1": analog_output(SignalType.VOLTAGE, 0, 4095),
                                      "AO2": analog_output(SignalType.CURRENT, 1, 1000,
                                                           data_type=ModbusDataType.UINT_16)})


@pytest.fixture
def mixed_model(monkeypatch) -> None:
    original = dac_model.get_model

    def get_model(name: str):
        return MIXED_MODEL if name == "Gemischt" else original(name)

    monkeypatch.setattr(api, "get_model", get_model)
    monkeypatch.setattr(dac_config, "get_model", get_model)


def test_outputs_of_different_type_are_derived_from_model(mixed_model):
    config = create_config("Gemischt")

    assert list(config.output["analog"]) == ["AO1", "AO2"]
    assert config.configuration.full_signal_range == {"AO1": False, "AO2": False}


def test_read_outputs_of_different_type_uses_register_and_data_type_of_each_output(client, mixed_model):
    client.read_holding_registers.side_effect = [410, 200]
    io = api.create_io(create_config("Gemischt"))

    io.read()

    assert [c.args[:2] for c in client.read_holding_registers.call_args_list] == [
        (0, ModbusDataType.INT_16), (1, ModbusDataType.UINT_16)]
    assert io.io_state.analog_output == {"AO1": 0, "AO2": 0}


@pytest.mark.parametrize(
    "registers, expected",
    [
        pytest.param([410, 200], {"AO1": 0, "AO2": 0}, id="Minimum im Standardbereich"),
        pytest.param([4095, 1000], {"AO1": 100, "AO2": 100}, id="Maximum"),
        pytest.param([2252, 600], {"AO1": 50, "AO2": 50}, id="Mitte im Standardbereich"),
    ])
def test_read_outputs_of_different_type_converts_each_output_with_its_own_range(client, mixed_model, registers,
                                                                                expected):
    client.read_holding_registers.side_effect = registers
    io = api.create_io(create_config("Gemischt"))

    io.read()

    assert io.io_state.analog_output == expected


@pytest.mark.parametrize(
    "percent, full_signal_range, expected",
    [
        pytest.param(0, {"AO1": False, "AO2": False}, [(0, 410, ModbusDataType.INT_16),
                                                         (1, 200, ModbusDataType.UINT_16)], id="Standard: 0%"),
        pytest.param(100, {"AO1": False, "AO2": False}, [(0, 4095, ModbusDataType.INT_16),
                                                           (1, 1000, ModbusDataType.UINT_16)], id="Standard: 100%"),
        pytest.param(0, {"AO1": True, "AO2": True}, [(0, 0, ModbusDataType.INT_16),
                                                      (1, 0, ModbusDataType.UINT_16)], id="Komplett: 0%"),
        pytest.param(0, {"AO1": True, "AO2": False}, [(0, 0, ModbusDataType.INT_16),
                                                       (1, 200, ModbusDataType.UINT_16)],
                     id="Signalbereich je Ausgang"),
    ])
def test_write_outputs_of_different_type_uses_range_register_and_data_type_of_each_output(
        client, mixed_model, percent, full_signal_range, expected):
    io = api.create_io(create_config("Gemischt", full_signal_range=full_signal_range))

    io.write({"AO1": percent, "AO2": percent}, None)

    assert [c.args[:3] for c in client.write_register.call_args_list] == expected
