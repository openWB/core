from unittest.mock import Mock

import pytest

from modules.common.component_state import IoState
from modules.common.configurable_io import ConfigurableIo
from modules.io_devices.dimm_kit.config import IoLan


def create_io(read_state: IoState, writer: Mock) -> ConfigurableIo:
    io = ConfigurableIo(config=IoLan(id=1), component_reader=Mock(), component_writer=writer)
    io.io_state = read_state
    return io


@pytest.mark.parametrize(
    "requested, current, expected",
    [
        pytest.param(None, {"DO1": True}, {}, id="nichts angefordert"),
        pytest.param({"DO1": True}, None, {"DO1": True}, id="kein bekannter Zustand"),
        pytest.param({"DO1": True}, {"DO1": True, "DO2": False}, {}, id="unverändert"),
        pytest.param({"DO2": True}, {"DO1": True, "DO2": False}, {"DO2": True}, id="einzelner Ausgang geändert"),
        pytest.param({"DO1": False, "DO2": False}, {"DO1": True, "DO2": False}, {"DO1": False},
                     id="nur geänderte Ausgänge"),
        pytest.param({"AO2": 50}, {"AO1": 10}, {"AO2": 50}, id="Ausgang noch nicht bekannt"),
    ])
def test_get_changed_outputs(requested, current, expected):
    assert ConfigurableIo.get_changed_outputs(requested, current) == expected


def test_write_only_changed_outputs():
    writer = Mock(return_value=None)
    io = create_io(IoState(analog_output={"AO1": 10, "AO2": 20},
                           digital_output={"DO1": False, "DO2": False}), writer)

    io.write({"AO2": 30}, {"DO1": False, "DO2": True})

    writer.assert_called_once_with({"AO2": 30}, {"DO2": True})


def test_write_only_analog_output():
    writer = Mock(return_value=None)
    io = create_io(IoState(analog_output={"AO1": 10}, digital_output={"DO1": False}), writer)

    io.write({"AO1": 40}, None)

    writer.assert_called_once_with({"AO1": 40}, None)


def test_write_only_digital_output():
    writer = Mock(return_value=None)
    io = create_io(IoState(analog_output={"AO1": 10}, digital_output={"DO1": False}), writer)

    io.write(None, {"DO1": True})

    writer.assert_called_once_with(None, {"DO1": True})


def test_write_skips_unchanged_outputs():
    writer = Mock(return_value=None)
    io = create_io(IoState(analog_output={"AO1": 10}, digital_output={"DO1": False}), writer)

    io.write({"AO1": 10}, {"DO1": False})
    io.write(None, None)

    writer.assert_not_called()


def test_write_manual_output_without_request():
    writer = Mock(return_value=None)
    io = create_io(IoState(analog_output={"AO1": 10}, digital_output={"DO1": False}), writer)
    io.set_manual = {"analog_output": {"AO1": 70}, "digital_output": {"DO1": True}}

    io.write(None, None)

    writer.assert_called_once_with({"AO1": 70}, {"DO1": True})


def test_write_stores_returned_state():
    new_state = IoState(analog_output={"AO1": 40})
    writer = Mock(return_value=new_state)
    io = create_io(IoState(analog_output={"AO1": 10}), writer)

    io.write({"AO1": 40}, None)

    assert io.io_state is new_state
