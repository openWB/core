import pytest

from modules.io_devices.dac.model import (Model, get_model, get_register_range, percent_to_register,
                                          register_to_percent)


@pytest.mark.parametrize("full_signal_range", [False, True], ids=["Standard", "Komplett"])
@pytest.mark.parametrize("model", list(Model), ids=lambda model: model.name)
def test_percent_register_roundtrip(model, full_signal_range):
    settings = model.value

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
    assert get_register_range(get_model(model_name), full_signal_range) == expected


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
    assert percent_to_register(percent, get_model(model_name), full_signal_range) == expected


@pytest.mark.parametrize(
    "percent, full_signal_range, expected",
    [
        pytest.param(-5, True, 0, id="negativ"),
        pytest.param(-5, False, 100, id="negativ, Standard bleibt am Live Zero"),
        pytest.param(150, True, 1000, id="über 100%"),
        pytest.param(49.6, True, 500, id="Fließkommazahl wird gerundet"),
    ])
def test_percent_to_register_limits_value(percent, full_signal_range, expected):
    assert percent_to_register(percent, get_model("N4Dac02"), full_signal_range) == expected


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
    assert register_to_percent(register, get_model("DA02"), full_signal_range) == expected


def test_unknown_model_raises():
    with pytest.raises(ValueError):
        get_model("unbekannt")


def test_all_models_have_outputs_with_distinct_registers():
    for model in Model:
        registers = list(model.value["outputs"].values())
        assert registers and len(registers) == len(set(registers))
