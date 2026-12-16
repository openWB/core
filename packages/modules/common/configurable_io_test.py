import threading
import time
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


def test_written_outputs_are_cached_if_writer_returns_none():
    writer = Mock(return_value=None)
    io = create_io(IoState(analog_output={"AO1": 10}, digital_output={"DO1": False, "DO2": False}), writer)

    io.write({"AO1": 40}, {"DO1": True})

    assert io.io_state.analog_output == {"AO1": 40}
    assert io.io_state.digital_output == {"DO1": True, "DO2": False}


def test_second_partial_request_before_next_read_is_compared_with_cached_outputs():
    writer = Mock(return_value=None)
    io = create_io(IoState(digital_output={"DO1": False, "DO2": False}), writer)

    io.write(None, {"DO1": True})
    io.write(None, {"DO1": True, "DO2": True})

    assert [c.args for c in writer.call_args_list] == [(None, {"DO1": True}), (None, {"DO2": True})]


def test_request_to_restore_an_output_changed_before_is_not_dropped():
    writer = Mock(return_value=None)
    io = create_io(IoState(digital_output={"DO1": True}), writer)

    io.write(None, {"DO1": False})
    io.write(None, {"DO1": True})

    assert [c.args for c in writer.call_args_list] == [(None, {"DO1": False}), (None, {"DO1": True})]


def test_cached_outputs_keep_inputs_and_other_outputs():
    state = IoState(analog_input={"AI1": 1.5}, digital_input={"DI1": True},
                    analog_output={"AO1": 10, "AO2": 20}, digital_output={"DO1": False})
    io = create_io(state, Mock(return_value=None))

    io.write({"AO2": 30}, None)

    assert io.io_state.analog_input == {"AI1": 1.5}
    assert io.io_state.digital_input == {"DI1": True}
    assert io.io_state.analog_output == {"AO1": 10, "AO2": 30}
    assert io.io_state.digital_output == {"DO1": False}


def test_cached_outputs_are_not_changed_if_writing_fails():
    io = create_io(IoState(digital_output={"DO1": False}), Mock(side_effect=ValueError("Verbindung fehlgeschlagen")))

    io.write(None, {"DO1": True})

    assert io.io_state.digital_output == {"DO1": False}


def test_read_replaces_cached_outputs():
    io = ConfigurableIo(config=IoLan(id=1), component_reader=Mock(return_value=IoState(digital_output={"DO1": False})),
                        component_writer=Mock(return_value=None))

    io.write(None, {"DO1": True})
    io.read()

    assert io.io_state.digital_output == {"DO1": False}


def test_read_and_write_are_serialized():
    reading = threading.Event()
    release_read = threading.Event()

    def reader() -> IoState:
        reading.set()
        release_read.wait(2)
        # Zustand, wie er zu Beginn des Lesens vorlag
        return IoState(analog_output={"AO1": 10})

    writer = Mock(return_value=None)
    io = ConfigurableIo(config=IoLan(id=1), component_reader=reader, component_writer=writer)
    read_thread = threading.Thread(target=io.read)
    read_thread.start()
    assert reading.wait(2)
    write_thread = threading.Thread(target=io.write, args=({"AO1": 40}, None))
    write_thread.start()
    time.sleep(0.1)

    writer.assert_not_called()
    release_read.set()
    read_thread.join(2)
    write_thread.join(2)

    writer.assert_called_once_with({"AO1": 40}, None)
    assert io.io_state.analog_output == {"AO1": 40}
