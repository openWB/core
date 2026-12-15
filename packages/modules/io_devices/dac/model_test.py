import pytest

from modules.common.analog_output import SignalType, get_register_range
from modules.io_devices.dac.model import Model, get_model


def get_output(model_name: str, output: str = "AO1"):
    return get_model(model_name)["analog_outputs"][output]


@pytest.mark.parametrize(
    "model_name, register, full_signal_range, expected",
    [
        pytest.param("N4Dac02", 1, True, (0, 1000), id="N4Dac02 komplett (0-10V)"),
        pytest.param("N4Dac02", 1, False, (100, 1000), id="N4Dac02 Standard (1-10V)"),
        pytest.param("DA02", 500, True, (0, 4000), id="DA02 komplett (0-10V)"),
        pytest.param("DA02", 500, False, (400, 4000), id="DA02 Standard (1-10V)"),
        pytest.param("AA02B", 500, True, (0, 4095), id="AA02B komplett (0-20mA)"),
        pytest.param("AA02B", 500, False, (819, 4095), id="AA02B Standard (4-20mA)"),
    ])
def test_register_and_range_of_models(model_name, register, full_signal_range, expected):
    output = get_output(model_name)

    assert output["register"] == register
    assert get_register_range(output, full_signal_range) == expected


@pytest.mark.parametrize(
    "model_name, signal_type",
    [
        pytest.param("N4Dac02", SignalType.VOLTAGE, id="N4Dac02"),
        pytest.param("DA02", SignalType.VOLTAGE, id="DA02"),
        pytest.param("AA02B", SignalType.CURRENT, id="AA02B"),
    ])
def test_signal_type_of_models(model_name, signal_type):
    assert get_model(model_name)["analog_outputs"] == {"AO1": get_output(model_name)}
    assert get_output(model_name)["signal_type"] == signal_type


@pytest.mark.parametrize("model", list(Model), ids=lambda model: model.name)
def test_models_have_only_analog_outputs(model):
    assert list(model.value["analog_outputs"]) == ["AO1"]
    assert model.value["digital_outputs"] == {}


def test_unknown_model_raises():
    with pytest.raises(ValueError):
        get_model("unbekannt")
