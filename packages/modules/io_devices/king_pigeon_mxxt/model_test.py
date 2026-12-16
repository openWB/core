import pytest

from modules.common.analog_output import SignalType, get_register_range
from modules.io_devices.king_pigeon_mxxt.model import Model, get_model, mxxt_model


def test_m120t():
    model = get_model("M120T")

    assert list(model["analog_outputs"]) == ["AO1", "AO2"]
    assert [output["register"] for output in model["analog_outputs"].values()] == [0, 1]
    assert model["digital_outputs"] == {"DO1": 0, "DO2": 1, "DO3": 2, "DO4": 3}


@pytest.mark.parametrize("model", list(Model), ids=lambda model: model.name)
def test_analog_outputs_have_12_bit_range_of_0_to_10_volt(model):
    for output in model.value["analog_outputs"].values():
        assert output["signal_type"] == SignalType.VOLTAGE
        assert get_register_range(output, True) == (0, 4095)
        assert get_register_range(output, False) == (410, 4095)


@pytest.mark.parametrize(
    "analog_outputs, digital_outputs, expected_analog, expected_digital",
    [
        pytest.param(0, 0, {}, {}, id="keine Ausgänge"),
        pytest.param(2, 0, {"AO1": 0, "AO2": 1}, {}, id="nur analoge Ausgänge"),
        pytest.param(0, 8, {}, {f"DO{channel}": channel - 1 for channel in range(1, 9)}, id="nur digitale Ausgänge"),
        pytest.param(2, 16, {"AO1": 0, "AO2": 1}, {f"DO{channel}": channel - 1 for channel in range(1, 17)},
                     id="Baureihe mit 16 digitalen Ausgängen"),
    ])
def test_models_of_the_series_differ_in_the_number_of_channels(analog_outputs, digital_outputs, expected_analog,
                                                               expected_digital):
    model = mxxt_model("Test", analog_outputs=analog_outputs, digital_outputs=digital_outputs)

    assert model["name"] == "Test"
    assert {name: output["register"] for name, output in model["analog_outputs"].items()} == expected_analog
    assert model["digital_outputs"] == expected_digital


def test_unknown_model_raises():
    with pytest.raises(ValueError, match="MxxT"):
        get_model("unbekannt")
