from unittest.mock import MagicMock, Mock

import pytest

from modules.common.component_state import IoState
from modules.io_devices.dimm_kit import api
from modules.io_devices.dimm_kit.api import merge_digital_output
from modules.io_devices.dimm_kit.config import IoLan, IoLanConfiguration

ALL_FALSE = {f"DO{pin}": False for pin in range(1, 9)}


@pytest.mark.parametrize(
    "requested, current, expected_true",
    [
        pytest.param({"DO3": True}, None, ["DO3"], id="einzelner Ausgang ohne bekannten Zustand"),
        pytest.param({"DO3": True}, ALL_FALSE, ["DO3"], id="einzelner Ausgang"),
        pytest.param({"DO3": False}, {**ALL_FALSE, "DO1": True, "DO3": True}, ["DO1"],
                     id="fehlende Ausgänge aus gelesenem Zustand"),
        pytest.param({"DO1": True, "DO8": True}, {**ALL_FALSE, "DO5": True}, ["DO1", "DO5", "DO8"],
                     id="nicht benachbarte Ausgänge"),
        pytest.param({"DO2": True}, {"DO1": True}, ["DO1", "DO2"], id="unvollständiger gelesener Zustand"),
    ])
def test_merge_digital_output(requested, current, expected_true):
    result = merge_digital_output(requested, current)

    assert list(result.keys()) == [f"DO{pin}" for pin in range(1, 9)]
    assert [pin for pin, value in result.items() if value] == expected_true


@pytest.fixture
def io_and_client(monkeypatch):
    client = MagicMock()
    monkeypatch.setattr(api, "ModbusTcpClient_", Mock(return_value=client))
    io = api.create_io(IoLan(id=1, configuration=IoLanConfiguration(host="192.168.0.10", modbus_id=3)))
    io.io_state = IoState(digital_output=ALL_FALSE.copy())
    client.reset_mock()
    return io, client


@pytest.mark.parametrize(
    "requested, expected_values",
    [
        pytest.param({"DO3": True}, [False, False, True, False, False, False, False, False],
                     id="einzelner Ausgang"),
        pytest.param({"DO1": True, "DO8": True}, [True, False, False, False, False, False, False, True],
                     id="nicht benachbarte Ausgänge"),
        pytest.param({f"DO{pin}": True for pin in range(1, 9)}, [True] * 8, id="alle Ausgänge"),
    ])
def test_write_uses_single_modbus_write(io_and_client, requested, expected_values):
    io, client = io_and_client

    io.write(None, requested)

    client.write_coils.assert_called_once_with(0x10, expected_values, unit=3)


def test_write_keeps_last_read_state_of_other_outputs(io_and_client):
    io, client = io_and_client
    io.io_state = IoState(digital_output={**ALL_FALSE, "DO1": True, "DO5": True})

    io.write(None, {"DO3": True})

    client.write_coils.assert_called_once_with(
        0x10, [True, False, True, False, True, False, False, False], unit=3)


def test_write_does_nothing_if_outputs_are_unchanged(io_and_client):
    io, client = io_and_client

    io.write(None, {"DO1": False, "DO2": False})
    io.write(None, None)

    client.write_coils.assert_not_called()


def test_initializer_uses_single_modbus_write(monkeypatch):
    client = MagicMock()
    monkeypatch.setattr(api, "ModbusTcpClient_", Mock(return_value=client))
    config = IoLan(id=1, configuration=IoLanConfiguration(host="192.168.0.10", modbus_id=3))
    config.output["digital"]["DO2"] = True

    api.create_io(config)

    client.write_coils.assert_called_once_with(0x10, [False, True] + [False] * 6, unit=3)


def test_partial_requests_without_read_in_between_keep_previous_changes(io_and_client):
    io, client = io_and_client

    io.write(None, {"DO1": True})
    io.write(None, {"DO3": True})

    assert [c.args[:2] for c in client.write_coils.call_args_list] == [
        (0x10, [True, False, False, False, False, False, False, False]),
        (0x10, [True, False, True, False, False, False, False, False])]


def test_repeated_request_without_read_in_between_is_not_written_again(io_and_client):
    io, client = io_and_client

    io.write(None, {"DO2": True})
    io.write(None, {"DO2": True})

    client.write_coils.assert_called_once()
