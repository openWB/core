from threading import Event, enumerate as running_threads
import time
from unittest.mock import Mock

import pytest

from modules import loadvars


@pytest.fixture
def optional_data(monkeypatch):
    monkeypatch.setattr(loadvars, "data", Mock())
    monkeypatch.setattr(loadvars, "Pub", Mock())
    monkeypatch.setattr(loadvars, "wait_for_module_update_completed", Mock())
    monkeypatch.setattr(loadvars, "get_price_value_store", Mock())
    loadvars.data.data.general_data.data.control_interval = 1.5
    optional = loadvars.data.data.optional_data
    optional.et_price_update_required.return_value = True
    for module in ("grid_fee", "pv_price", "bat_price", "feed_in_price", "cp_price"):
        setattr(optional, f"{module}_module", None)
    return optional


def _join_update_threads():
    for thread in running_threads():
        if thread.name.startswith("update values"):
            thread.join(5)


def test_hanging_price_update_does_not_block_the_control_loop(optional_data):
    release = Event()
    optional_data.flexible_tariff_module = Mock(update=lambda: release.wait(10))
    loadvars_ = loadvars.Loadvars()

    start = time.monotonic()
    loadvars_.ep_get_prices()
    elapsed = time.monotonic() - start
    release.set()
    _join_update_threads()

    assert elapsed < 1.5


def test_price_update_that_finishes_in_time_is_awaited(optional_data):
    finished = Event()
    optional_data.flexible_tariff_module = Mock(update=finished.set)
    loadvars_ = loadvars.Loadvars()

    loadvars_.ep_get_prices()

    assert finished.is_set()
    loadvars_.price_value_store.update.assert_called_once()
