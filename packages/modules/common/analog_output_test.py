import pytest

from modules.common.analog_output import (SignalType, analog_output, get_register_range, percent_to_register,
                                          register_to_percent)
from modules.common.modbus import ModbusDataType

VOLTAGE_1000 = analog_output(SignalType.VOLTAGE, 1, 1000)
VOLTAGE_4000 = analog_output(SignalType.VOLTAGE, 500, 4000)
VOLTAGE_4095 = analog_output(SignalType.VOLTAGE, 0, 4095)
CURRENT_1000 = analog_output(SignalType.CURRENT, 1, 1000)
CURRENT_4095 = analog_output(SignalType.CURRENT, 500, 4095)
OUTPUTS = [pytest.param(output, id=name) for name, output in
           [("Spannung 0-1000", VOLTAGE_1000), ("Spannung 0-4000", VOLTAGE_4000), ("Spannung 0-4095", VOLTAGE_4095),
            ("Strom 0-1000", CURRENT_1000), ("Strom 0-4095", CURRENT_4095)]]


@pytest.mark.parametrize("full_signal_range", [False, True], ids=["Standard", "Komplett"])
@pytest.mark.parametrize("output", OUTPUTS)
def test_percent_register_roundtrip(output, full_signal_range):
    for percent in range(0, 101):
        register = percent_to_register(percent, output, full_signal_range)
        assert register_to_percent(register, output, full_signal_range) == percent


@pytest.mark.parametrize(
    "output, full_signal_range, expected",
    [
        pytest.param(VOLTAGE_1000, True, (0, 1000), id="Spannung komplett (0-10V)"),
        pytest.param(VOLTAGE_1000, False, (100, 1000), id="Spannung Standard (1-10V)"),
        pytest.param(VOLTAGE_4000, False, (400, 4000), id="Spannung Standard, Bereich 4000"),
        pytest.param(VOLTAGE_4095, True, (0, 4095), id="Spannung komplett, Bereich 4095"),
        pytest.param(VOLTAGE_4095, False, (410, 4095), id="Spannung Standard, Bereich 4095"),
        pytest.param(CURRENT_4095, True, (0, 4095), id="Strom komplett (0-20mA)"),
        pytest.param(CURRENT_4095, False, (819, 4095), id="Strom Standard (4-20mA)"),
        pytest.param(CURRENT_1000, False, (200, 1000), id="Strom Standard, Bereich 1000"),
    ])
def test_get_register_range(output, full_signal_range, expected):
    assert get_register_range(output, full_signal_range) == expected


@pytest.mark.parametrize(
    "output, percent, full_signal_range, expected",
    [
        pytest.param(VOLTAGE_1000, 0, True, 0, id="komplett: 0% entspricht 0V"),
        pytest.param(VOLTAGE_1000, 50, True, 500, id="komplett: Mitte"),
        pytest.param(VOLTAGE_1000, 100, True, 1000, id="komplett: Maximum"),
        pytest.param(VOLTAGE_1000, 0, False, 100, id="Standard: 0% entspricht 1V (Live Zero)"),
        pytest.param(VOLTAGE_1000, 50, False, 550, id="Standard: Mitte"),
        pytest.param(VOLTAGE_1000, 100, False, 1000, id="Standard: Maximum"),
        pytest.param(VOLTAGE_4000, 0, False, 400, id="Bereich 4000 Standard Minimum"),
        pytest.param(VOLTAGE_4000, 100, False, 4000, id="Bereich 4000 Maximum"),
        pytest.param(VOLTAGE_4095, 0, False, 410, id="Bereich 4095 Standard Minimum"),
        pytest.param(VOLTAGE_4095, 100, False, 4095, id="Bereich 4095 Maximum"),
        pytest.param(CURRENT_4095, 0, False, 819, id="Strom Standard: 0% entspricht 4mA"),
        pytest.param(CURRENT_4095, 0, True, 0, id="Strom komplett: 0% entspricht 0mA"),
    ])
def test_percent_to_register(output, percent, full_signal_range, expected):
    assert percent_to_register(percent, output, full_signal_range) == expected


@pytest.mark.parametrize(
    "percent, full_signal_range, expected",
    [
        pytest.param(-5, True, 0, id="negativ"),
        pytest.param(-5, False, 100, id="negativ, Standard bleibt am Live Zero"),
        pytest.param(150, True, 1000, id="über 100%"),
        pytest.param(49.6, True, 500, id="Fließkommazahl wird gerundet"),
    ])
def test_percent_to_register_limits_value(percent, full_signal_range, expected):
    assert percent_to_register(percent, VOLTAGE_1000, full_signal_range) == expected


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
    assert register_to_percent(register, VOLTAGE_4000, full_signal_range) == expected


def test_outputs_of_different_type_use_their_own_range():
    assert get_register_range(VOLTAGE_4095, False) == (410, 4095)
    assert get_register_range(CURRENT_1000, False) == (200, 1000)


def test_analog_output_defaults_and_custom_values():
    default = analog_output(SignalType.VOLTAGE, 3, 1000)
    custom = analog_output(SignalType.CURRENT, 7, 4000, min_value=10, data_type=ModbusDataType.UINT_16)

    assert default == {"signal_type": SignalType.VOLTAGE, "register": 3, "min_value": 0, "max_value": 1000,
                       "data_type": ModbusDataType.INT_16}
    assert custom == {"signal_type": SignalType.CURRENT, "register": 7, "min_value": 10, "max_value": 4000,
                      "data_type": ModbusDataType.UINT_16}
