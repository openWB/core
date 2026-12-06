import logging

import pytest

from modules.devices.shelly.shelly.status_handler import parse_data, parse_temperatures

# real status dump from a Shelly Plug S without external temp probes attached (Discussion #3466,
# discussioncomment-19500699): ext_temperature is an empty dict, not missing/malformed data
GEN1_STATUS_WITHOUT_EXT_SENSORS = {
    "temperature": 38.73,
    "tmp": {"tC": 38.73, "tF": 101.71, "is_valid": True},
    "ext_sensors": {},
    "ext_temperature": {},
    "ext_humidity": {},
}


def test_parse_temperatures_returns_none_without_logging_error_when_no_ext_sensors(caplog):
    with caplog.at_level(logging.ERROR):
        result = parse_temperatures(GEN1_STATUS_WITHOUT_EXT_SENSORS, generation=1)

    assert result is None
    assert caplog.records == []


def test_parse_temperatures_gen1_reads_available_ext_sensors():
    status = {"ext_temperature": {"0": {"tC": 21.5}, "2": {"tC": 22.1}}}

    result = parse_temperatures(status, generation=1)

    assert result == [21.5, 22.1]


def test_parse_temperatures_still_logs_on_genuinely_malformed_value(caplog):
    status = {"ext_temperature": {"0": {"tC": "not-a-number"}}}

    with caplog.at_level(logging.ERROR):
        result = parse_temperatures(status, generation=1)

    assert result is None
    assert len(caplog.records) == 1


def test_parse_temperatures_logs_when_entry_present_but_missing_tc(caplog):
    status = {"ext_temperature": {"0": {"hwID": "28FF"}}}

    with caplog.at_level(logging.ERROR):
        result = parse_temperatures(status, generation=1)

    assert result is None
    assert len(caplog.records) == 1


def test_parse_temperatures_logs_instead_of_raising_when_entry_is_not_a_mapping():
    status = {"ext_temperature": {"0": 21.5}}

    result = parse_temperatures(status, generation=1)

    assert result is None


def test_parse_temperatures_gen2_without_ext_sensors_does_not_log(caplog):
    with caplog.at_level(logging.ERROR):
        result = parse_temperatures({}, generation=2)

    assert result is None
    assert caplog.records == []


# Shelly Dimmer 0/1-10V PM Gen3 (Discussion #4444): Messwerte stehen unter light:0
DIMMER_STATUS = {"light:0": {"id": 0, "output": True, "brightness": 20, "apower": 36.6, "voltage": 226.6,
                             "current": 0.216, "aenergy": {"total": 5944.106}}}


@pytest.mark.parametrize("channel", [None, 0])
def test_parse_data_dimmer_light_channel(channel):
    powers, voltages, currents, power_factors, power, frequency = parse_data(1, 1, DIMMER_STATUS, channel=channel)

    assert powers == [36.6, 0, 0]
    assert voltages == [226.6, 0, 0]
    assert currents == [0.216, 0, 0]
    assert power == 36.6


def test_parse_data_dimmer_without_measurement_is_unsupported():
    with pytest.raises(Exception, match="unsupported shelly device"):
        parse_data(1, 1, {"light:0": {"id": 0, "output": True}})
