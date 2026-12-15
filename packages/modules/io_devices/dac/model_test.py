import pytest

from modules.common.modbus import ModbusDataType
from modules.io_devices.dac.model import (Model, SignalType, analog_output, get_model, get_register_range,
                                          model_dict, percent_to_register, register_to_percent)

ANALOG_OUTPUTS = [pytest.param(model.name, output, id=f"{model.name}-{output}")
                  for model in Model for output in model.value["analog_outputs"]]

# Gerät mit analogen Ausgängen unterschiedlichen Typs und unterschiedlichen Registerbereichs
MIXED_MODEL = model_dict("Gemischt", {"AO1": analog_output(SignalType.VOLTAGE, 0, 4095),
                                      "AO2": analog_output(SignalType.CURRENT, 1, 1000)})


def get_output(model_name: str, output: str = "AO1"):
    return get_model(model_name)["analog_outputs"][output]


@pytest.mark.parametrize("full_signal_range", [False, True], ids=["Standard", "Komplett"])
@pytest.mark.parametrize("model_name, output", ANALOG_OUTPUTS)
def test_percent_register_roundtrip(model_name, output, full_signal_range):
    settings = get_output(model_name, output)

    for percent in range(0, 101):
        register = percent_to_register(percent, settings, full_signal_range)
        assert register_to_percent(register, settings, full_signal_range) == percent


@pytest.mark.parametrize(
    "model_name, full_signal_range, expected",
    [
        pytest.param("N4Dac02", True, (0, 1000), id="N4Dac02 komplett (0-10V)"),
        pytest.param("N4Dac02", False, (100, 1000), id="N4Dac02 Standard (1-10V)"),
        pytest.param("DA02", False, (400, 4000), id="DA02 Standard (1-10V)"),
        pytest.param("M120T", True, (0, 4095), id="M120T komplett (0-10V)"),
        pytest.param("AA02B", True, (0, 4095), id="AA02B komplett (0-20mA)"),
        pytest.param("AA02B", False, (819, 4095), id="AA02B Standard (4-20mA)"),
    ])
def test_get_register_range(model_name, full_signal_range, expected):
    assert get_register_range(get_output(model_name), full_signal_range) == expected


@pytest.mark.parametrize(
    "model_name, percent, full_signal_range, expected",
    [
        pytest.param("N4Dac02", 0, True, 0, id="komplett: 0% entspricht 0V"),
        pytest.param("N4Dac02", 50, True, 500, id="komplett: Mitte"),
        pytest.param("N4Dac02", 100, True, 1000, id="komplett: Maximum"),
        pytest.param("N4Dac02", 0, False, 100, id="Standard: 0% entspricht 1V (Live Zero)"),
        pytest.param("N4Dac02", 50, False, 550, id="Standard: Mitte"),
        pytest.param("N4Dac02", 100, False, 1000, id="Standard: Maximum"),
        pytest.param("DA02", 0, False, 400, id="DA02 Standard Minimum"),
        pytest.param("DA02", 100, False, 4000, id="DA02 Maximum"),
        pytest.param("M120T", 0, False, 410, id="M120T Standard Minimum"),
        pytest.param("M120T", 100, False, 4095, id="M120T Maximum"),
        pytest.param("AA02B", 0, False, 819, id="AA02B Standard: 0% entspricht 4mA"),
        pytest.param("AA02B", 0, True, 0, id="AA02B komplett: 0% entspricht 0mA"),
    ])
def test_percent_to_register(model_name, percent, full_signal_range, expected):
    assert percent_to_register(percent, get_output(model_name), full_signal_range) == expected


@pytest.mark.parametrize(
    "percent, full_signal_range, expected",
    [
        pytest.param(-5, True, 0, id="negativ"),
        pytest.param(-5, False, 100, id="negativ, Standard bleibt am Live Zero"),
        pytest.param(150, True, 1000, id="über 100%"),
        pytest.param(49.6, True, 500, id="Fließkommazahl wird gerundet"),
    ])
def test_percent_to_register_limits_value(percent, full_signal_range, expected):
    assert percent_to_register(percent, get_output("N4Dac02"), full_signal_range) == expected


@pytest.mark.parametrize(
    "register, full_signal_range, expected",
    [
        pytest.param(-10, True, 0, id="unter Minimum"),
        pytest.param(5000, True, 100, id="über Maximum"),
        pytest.param(2000, True, 50, id="komplett: Mitte"),
        pytest.param(0, False, 0, id="Standard: unterhalb des Live Zero"),
        pytest.param(400, False, 0, id="Standard: Live Zero"),
        pytest.param(2200, False, 50, id="Standard: Mitte"),
    ])
def test_register_to_percent_limits_value(register, full_signal_range, expected):
    assert register_to_percent(register, get_output("DA02"), full_signal_range) == expected


def test_unknown_model_raises():
    with pytest.raises(ValueError):
        get_model("unbekannt")


@pytest.mark.parametrize(
    "model_name, signal_types",
    [
        pytest.param("N4Dac02", {"AO1": SignalType.VOLTAGE}, id="N4Dac02"),
        pytest.param("DA02", {"AO1": SignalType.VOLTAGE}, id="DA02"),
        pytest.param("M120T", {"AO1": SignalType.VOLTAGE, "AO2": SignalType.VOLTAGE}, id="M120T"),
        pytest.param("AA02B", {"AO1": SignalType.CURRENT}, id="AA02B"),
    ])
def test_signal_type_of_analog_outputs(model_name, signal_types):
    outputs = get_model(model_name)["analog_outputs"]

    assert {output: settings["signal_type"] for output, settings in outputs.items()} == signal_types


def test_all_models_have_analog_outputs_with_distinct_registers():
    for model in Model:
        registers = [output["register"] for output in model.value["analog_outputs"].values()]
        assert registers and len(registers) == len(set(registers))


def test_analog_output_defaults_and_custom_values():
    default = analog_output(SignalType.VOLTAGE, 3, 1000)
    custom = analog_output(SignalType.CURRENT, 7, 4000, min_value=10, data_type=ModbusDataType.UINT_16)

    assert default == {"signal_type": SignalType.VOLTAGE, "register": 3, "min_value": 0, "max_value": 1000,
                       "data_type": ModbusDataType.INT_16}
    assert custom == {"signal_type": SignalType.CURRENT, "register": 7, "min_value": 10, "max_value": 4000,
                      "data_type": ModbusDataType.UINT_16}


@pytest.mark.parametrize(
    "output, full_signal_range, expected",
    [
        pytest.param("AO1", False, (410, 4095), id="Spannung Standard (1-10V)"),
        pytest.param("AO1", True, (0, 4095), id="Spannung komplett (0-10V)"),
        pytest.param("AO2", False, (200, 1000), id="Strom Standard (4-20mA)"),
        pytest.param("AO2", True, (0, 1000), id="Strom komplett (0-20mA)"),
    ])
def test_outputs_of_different_type_use_their_own_range(output, full_signal_range, expected):
    assert get_register_range(MIXED_MODEL["analog_outputs"][output], full_signal_range) == expected


@pytest.mark.parametrize("full_signal_range", [False, True], ids=["Standard", "Komplett"])
@pytest.mark.parametrize("output", ["AO1", "AO2"])
def test_percent_register_roundtrip_of_outputs_of_different_type(output, full_signal_range):
    settings = MIXED_MODEL["analog_outputs"][output]

    for percent in range(0, 101):
        register = percent_to_register(percent, settings, full_signal_range)
        assert register_to_percent(register, settings, full_signal_range) == percent


@pytest.mark.parametrize("model", list(Model), ids=lambda model: model.name)
def test_digital_outputs_are_contiguous(model):
    # Die Adressen werden in einer Anfrage gelesen.
    addresses = sorted(model.value["digital_outputs"].values())
    if addresses:
        assert addresses == list(range(addresses[0], addresses[0] + len(addresses)))


@pytest.mark.parametrize(
    "model_name, digital_outputs",
    [
        pytest.param("N4Dac02", {}, id="N4Dac02 hat keine digitalen Ausgänge"),
        pytest.param("DA02", {}, id="DA02 hat keine digitalen Ausgänge"),
        pytest.param("AA02B", {}, id="AA02B hat keine digitalen Ausgänge"),
        pytest.param("M120T", {"DO1": 0, "DO2": 1, "DO3": 2, "DO4": 3}, id="M120T laut Handbuch"),
    ])
def test_digital_outputs(model_name, digital_outputs):
    assert get_model(model_name)["digital_outputs"] == digital_outputs
