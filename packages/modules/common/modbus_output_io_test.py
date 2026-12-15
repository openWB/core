from unittest.mock import MagicMock, Mock

import pytest

from dataclass_utils import asdict
from modules.common.analog_output import SignalType, analog_output
from modules.common.component_state import IoState
from modules.common.io_setup import IoDeviceSetup
from modules.common.modbus import ModbusDataType
from modules.common.modbus_output_io import (ModelDict, create_modbus_output_io, init_full_signal_range, init_output,
                                             model_dict)

MODELS = {
    "Single": model_dict("Single", {"AO1": analog_output(SignalType.VOLTAGE, 1, 1000)}),
    "Dual": model_dict("Dual",
                       {"AO1": analog_output(SignalType.VOLTAGE, 0, 4095),
                        "AO2": analog_output(SignalType.VOLTAGE, 1, 4095)},
                       {f"DO{channel}": channel - 1 for channel in range(1, 5)}),
    # analoge Ausgänge unterschiedlichen Typs, Registerbereichs und Datentyps
    "Mixed": model_dict("Mixed",
                        {"AO1": analog_output(SignalType.VOLTAGE, 0, 4095),
                         "AO2": analog_output(SignalType.CURRENT, 1, 1000, data_type=ModbusDataType.UINT_16)}),
    "OneContact": model_dict("OneContact", {"AO1": analog_output(SignalType.VOLTAGE, 0, 4095)}, {"DO1": 5}),
}
DIGITAL_OUTPUTS = ["DO1", "DO2", "DO3", "DO4"]


def get_model(name: str) -> ModelDict:
    try:
        return MODELS[name]
    except KeyError:
        raise ValueError(f"Unbekanntes Modell: {name}") from None


class FakeConfiguration:
    def __init__(self, host="192.168.0.10", port=502, modbus_id=3, model="Single", full_signal_range=None):
        self.host = host
        self.port = port
        self.modbus_id = modbus_id
        self.model = model
        self.full_signal_range = init_full_signal_range(get_model, model, full_signal_range)


class FakeDevice(IoDeviceSetup[FakeConfiguration]):
    def __init__(self, name="Fake", type="fake", id=4, configuration=None, input=None, output=None):
        configuration = configuration or FakeConfiguration()
        super().__init__(name, type, id, configuration,
                         input={"analog": {}, "digital": {}} if input is None else input,
                         output=init_output(get_model, configuration.model) if output is None else output)


def create_config(model: str = "Single", host: str = "192.168.0.10", full_signal_range=None, **kwargs) -> FakeDevice:
    return FakeDevice(configuration=FakeConfiguration(host=host, model=model, full_signal_range=full_signal_range),
                      **kwargs)


@pytest.fixture
def client() -> MagicMock:
    mock = MagicMock()
    mock.__enter__.return_value = mock
    mock.read_coils.return_value = [False] * 4
    return mock


@pytest.fixture
def create_client(client) -> Mock:
    return Mock(return_value=client)


@pytest.fixture
def create_io(create_client):
    return lambda config: create_modbus_output_io(config, get_model, create_client)


def config_publishes(mock_pub: Mock) -> list:
    return [c for c in mock_pub.pub.call_args_list if c.args[0].endswith("/config")]


@pytest.mark.parametrize(
    "model, analog_outputs, digital_outputs",
    [
        pytest.param("Single", ["AO1"], [], id="ein analoger Ausgang"),
        pytest.param("Dual", ["AO1", "AO2"], DIGITAL_OUTPUTS, id="analoge und digitale Ausgänge"),
        pytest.param("Mixed", ["AO1", "AO2"], [], id="analoge Ausgänge unterschiedlichen Typs"),
    ])
def test_outputs_are_derived_from_model(model, analog_outputs, digital_outputs):
    config = create_config(model)

    assert list(config.output["analog"]) == analog_outputs
    assert list(config.output["digital"]) == digital_outputs


def test_initial_values_of_outputs():
    assert create_config("Dual").output == {"analog": {"AO1": 0, "AO2": 0},
                                            "digital": {pin: False for pin in DIGITAL_OUTPUTS}}


def test_unknown_model_raises_when_outputs_are_derived():
    with pytest.raises(ValueError):
        init_output(get_model, "unbekannt")


def test_signal_range_defaults_to_standard_range_per_output():
    assert create_config("Dual").configuration.full_signal_range == {"AO1": False, "AO2": False}


def test_signal_range_is_derived_from_model_and_keeps_settings():
    config = create_config("Dual", full_signal_range={"AO1": True, "AO3": True})

    assert config.configuration.full_signal_range == {"AO1": True, "AO2": False}


def test_signal_range_of_unknown_model_is_kept():
    assert init_full_signal_range(get_model, "unbekannt", {"AO1": True}) == {"AO1": True}


def test_read_converts_registers_to_percent(client, create_io):
    client.read_holding_registers.return_value = 500
    io = create_io(create_config("Single", full_signal_range={"AO1": True}))

    io.read()

    client.read_holding_registers.assert_called_once_with(1, ModbusDataType.INT_16, unit=3)
    assert io.io_state.analog_output == {"AO1": 50}


def test_read_uses_signal_range_per_output(client, create_io):
    client.read_holding_registers.side_effect = [410, 410]
    io = create_io(create_config("Dual", full_signal_range={"AO1": False, "AO2": True}))

    io.read()

    assert [c.args[0] for c in client.read_holding_registers.call_args_list] == [0, 1]
    assert io.io_state.analog_output == {"AO1": 0, "AO2": 10}


def test_read_multiple_outputs(client, create_io):
    client.read_holding_registers.side_effect = [410, 4095]
    io = create_io(create_config("Dual"))

    io.read()

    assert io.io_state.analog_output == {"AO1": 0, "AO2": 100}


def test_read_digital_outputs(client, create_io):
    client.read_holding_registers.return_value = 0
    client.read_coils.return_value = [True, False, True, False]
    io = create_io(create_config("Dual"))

    io.read()

    client.read_coils.assert_called_once_with(0, 4, unit=3)
    assert io.io_state.digital_output == {"DO1": True, "DO2": False, "DO3": True, "DO4": False}


def test_read_single_digital_output(client, create_io):
    client.read_holding_registers.return_value = 0
    client.read_coils.return_value = True
    io = create_io(create_config("OneContact"))

    io.read()

    client.read_coils.assert_called_once_with(5, 1, unit=3)
    assert io.io_state.digital_output == {"DO1": True}


@pytest.mark.parametrize("model", ["Single", "Mixed"])
def test_read_models_without_digital_outputs(client, create_io, model):
    client.read_holding_registers.return_value = 0
    io = create_io(create_config(model))

    io.read()

    client.read_coils.assert_not_called()
    assert io.io_state.digital_output is None


def test_read_reports_no_inputs(client, create_io):
    client.read_holding_registers.return_value = 0
    io = create_io(create_config("Dual"))

    io.read()

    assert io.io_state.analog_input is None
    assert io.io_state.digital_input is None


def test_write_converts_percent_to_register(client, create_io):
    io = create_io(create_config("Single", full_signal_range={"AO1": True}))

    io.write({"AO1": 50}, None)

    client.write_register.assert_called_once()
    assert client.write_register.call_args.args[:2] == (1, 500)
    assert client.write_register.call_args.kwargs == {"unit": 3}


@pytest.mark.parametrize(
    "full_signal_range, percent, expected_register",
    [
        pytest.param(False, 0, 100, id="Standard: 0% entspricht 1V"),
        pytest.param(True, 0, 0, id="komplett: 0% entspricht 0V"),
        pytest.param(False, 100, 1000, id="Standard: 100%"),
        pytest.param(True, 100, 1000, id="komplett: 100%"),
    ])
def test_write_uses_signal_range_of_output(client, create_io, full_signal_range, percent, expected_register):
    io = create_io(create_config("Single", full_signal_range={"AO1": full_signal_range}))

    io.write({"AO1": percent}, None)

    assert client.write_register.call_args.args[:2] == (1, expected_register)


def test_write_uses_signal_range_per_output(client, create_io):
    io = create_io(create_config("Dual", full_signal_range={"AO1": True, "AO2": False}))

    io.write({"AO1": 0, "AO2": 0}, None)

    assert [c.args[:2] for c in client.write_register.call_args_list] == [(0, 0), (1, 410)]


def test_write_only_requested_output(client, create_io):
    io = create_io(create_config("Dual"))

    io.write({"AO2": 100}, None)

    assert [c.args[:2] for c in client.write_register.call_args_list] == [(1, 4095)]


def test_write_skips_unchanged_output(client, create_io):
    io = create_io(create_config("Single"))
    io.io_state = IoState(analog_output={"AO1": 40})

    io.write({"AO1": 40}, None)

    client.write_register.assert_not_called()


def test_write_manual_output_is_rounded_and_limited(client, create_io):
    io = create_io(create_config("Single", full_signal_range={"AO1": True}))
    io.set_manual = {"analog_output": {"AO1": 250.4}, "digital_output": {}}

    io.write(None, None)

    assert client.write_register.call_args.args[:2] == (1, 1000)


def test_write_unknown_output_is_not_written(client, create_io):
    io = create_io(create_config("Single"))

    io.write({"AO2": 50}, None)
    io.write(None, {"DO1": True})

    client.write_register.assert_not_called()
    client.write_single_coil.assert_not_called()


@pytest.mark.parametrize("output, address", [("DO1", 0), ("DO2", 1), ("DO3", 2), ("DO4", 3)])
@pytest.mark.parametrize("value", [True, False])
def test_write_digital_output_with_single_coil(client, create_io, output, address, value):
    io = create_io(create_config("Dual"))
    io.io_state = IoState(digital_output={pin: not value for pin in DIGITAL_OUTPUTS})

    io.write(None, {output: value})

    client.write_single_coil.assert_called_once_with(address, value, unit=3)
    client.write_register.assert_not_called()


def test_write_only_changed_digital_outputs(client, create_io):
    io = create_io(create_config("Dual"))
    io.io_state = IoState(digital_output={"DO1": True, "DO2": False, "DO3": False, "DO4": False})

    io.write(None, {"DO1": True, "DO2": True, "DO3": False})

    client.write_single_coil.assert_called_once_with(1, True, unit=3)


def test_write_analog_and_digital_outputs(client, create_io):
    io = create_io(create_config("Dual", full_signal_range={"AO1": True}))
    io.io_state = IoState(analog_output={"AO1": 0}, digital_output={"DO4": False})

    io.write({"AO1": 100}, {"DO4": True})

    assert client.write_register.call_args.args[:2] == (0, 4095)
    client.write_single_coil.assert_called_once_with(3, True, unit=3)


def test_write_manual_digital_output(client, create_io):
    io = create_io(create_config("Dual"))
    io.io_state = IoState(digital_output={"DO2": False})
    io.set_manual = {"analog_output": {}, "digital_output": {"DO2": True}}

    io.write(None, None)

    client.write_single_coil.assert_called_once_with(1, True, unit=3)


def test_without_host_nothing_is_written(client, create_client, create_io):
    io = create_io(create_config(host=None))

    io.write({"AO1": 50}, None)
    io.read()

    create_client.assert_not_called()
    client.write_register.assert_not_called()


def test_client_is_created_with_host_and_port(create_client, create_io):
    create_io(create_config())

    create_client.assert_called_once_with("192.168.0.10", 502)


def test_outputs_matching_model_are_not_published(client, mock_pub, create_io):
    create_io(create_config("Dual"))

    assert config_publishes(mock_pub) == []


def test_outputs_not_matching_model_are_corrected_and_published(client, mock_pub, create_io):
    config = create_config("Dual", output=init_output(get_model, "Single"))

    io = create_io(config)

    assert list(io.config.output["analog"]) == ["AO1", "AO2"]
    assert list(io.config.output["digital"]) == DIGITAL_OUTPUTS
    published = config_publishes(mock_pub)
    assert len(published) == 1
    topic, payload = published[0].args
    assert topic == "openWB/set/system/io/4/config"
    assert payload == asdict(config)
    assert list(payload["output"]["analog"]) == ["AO1", "AO2"]
    assert list(payload["output"]["digital"]) == DIGITAL_OUTPUTS
    assert payload["configuration"]["model"] == "Dual"
    assert payload["configuration"]["full_signal_range"] == {"AO1": False, "AO2": False}


def test_model_change_keeps_signal_range_of_remaining_outputs(client, mock_pub, create_io):
    config = create_config("Single", full_signal_range={"AO1": True}, output=init_output(get_model, "Single"))
    config.configuration.model = "Dual"

    io = create_io(config)

    assert io.config.configuration.full_signal_range == {"AO1": True, "AO2": False}
    assert config_publishes(mock_pub)[0].args[1]["configuration"]["full_signal_range"] == {"AO1": True, "AO2": False}


def test_unknown_model_does_not_publish_config(client, mock_pub, create_io):
    create_io(create_config("unbekannt", output=init_output(get_model, "Single")))

    assert config_publishes(mock_pub) == []


def test_read_outputs_of_different_type_uses_register_and_data_type_of_each_output(client, create_io):
    client.read_holding_registers.side_effect = [410, 200]
    io = create_io(create_config("Mixed"))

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
def test_read_outputs_of_different_type_converts_each_output_with_its_own_range(client, create_io, registers,
                                                                                expected):
    client.read_holding_registers.side_effect = registers
    io = create_io(create_config("Mixed"))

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
        client, create_io, percent, full_signal_range, expected):
    io = create_io(create_config("Mixed", full_signal_range=full_signal_range))

    io.write({"AO1": percent, "AO2": percent}, None)

    assert [c.args[:3] for c in client.write_register.call_args_list] == expected
