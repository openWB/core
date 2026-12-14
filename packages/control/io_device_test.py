from types import SimpleNamespace

import pytest

from control import data
from control.io_device import IoOutputRequests


@pytest.fixture(autouse=True)
def io_states(monkeypatch) -> None:
    monkeypatch.setattr(data, "data", SimpleNamespace(io_states={"io_states1": object(), "io_states2": object()}),
                        raising=False)


def test_collects_only_requested_outputs():
    requests = IoOutputRequests()

    requests.set_digital(1, "DO2", True)
    requests.set_analog(1, "AO1", 55.5)
    requests.set_digital(2, "DO1", False)

    assert requests.get(1) == ({"AO1": 55.5}, {"DO2": True})
    assert requests.get(2) == (None, {"DO1": False})


def test_unknown_device_has_no_requests():
    assert IoOutputRequests().get(1) == (None, None)


def test_last_request_per_output_wins():
    requests = IoOutputRequests()

    requests.set_digital(1, "DO1", True)
    requests.set_digital(1, "DO1", False)

    assert requests.get(1) == (None, {"DO1": False})


@pytest.mark.parametrize("setter, value", [("set_digital", True), ("set_analog", 10)])
def test_request_for_unknown_device_raises(setter, value):
    with pytest.raises(KeyError):
        getattr(IoOutputRequests(), setter)(9, "DO1", value)
