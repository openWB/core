import pytest

from modules.common.component_state import IoState
from modules.io_devices.add_on import api
from modules.io_devices.add_on.config import AddOn, AddOnConfiguration

TOPIC = "openWB/set/internal_io/states/set/digital_output"


@pytest.fixture
def io(monkeypatch, mock_pub):
    monkeypatch.setattr(api, "pub_single", lambda *args, **kwargs: None)
    io = api.create_io(AddOn(id=1, configuration=AddOnConfiguration(host="localhost")))
    io.io_state = IoState(digital_output={"LED1": False, "LED2": False, "LED3": False})
    mock_pub.pub.reset_mock()
    return io


def published(mock_pub) -> list:
    return [c.args[1] for c in mock_pub.pub.call_args_list if c.args[0] == TOPIC]


def test_changed_output_is_published_with_the_complete_state(io, mock_pub):
    io.write(None, {"LED2": True})

    assert published(mock_pub) == [{"LED1": False, "LED2": True, "LED3": False}]


def test_partial_requests_without_read_in_between_keep_previous_changes(io, mock_pub):
    io.write(None, {"LED1": True})
    io.write(None, {"LED3": True})

    assert published(mock_pub) == [{"LED1": True, "LED2": False, "LED3": False},
                                   {"LED1": True, "LED2": False, "LED3": True}]


def test_unchanged_output_is_not_published(io, mock_pub):
    io.write(None, {"LED1": False})

    assert published(mock_pub) == []
