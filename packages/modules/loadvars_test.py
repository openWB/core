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
    started = Event()

    def hanging_update():
        started.set()
        release.wait(10)

    optional_data.flexible_tariff_module = Mock(update=hanging_update)
    loadvars_ = loadvars.Loadvars()

    start = time.monotonic()
    loadvars_.ep_get_prices()
    elapsed = time.monotonic() - start
    update_was_started = started.wait(1)
    release.set()
    _join_update_threads()

    assert update_was_started
    assert elapsed < 1.5


def test_price_update_that_finishes_in_time_is_awaited(optional_data):
    finished = Event()

    def slow_update():
        time.sleep(0.2)
        finished.set()

    optional_data.flexible_tariff_module = Mock(update=slow_update)
    loadvars_ = loadvars.Loadvars()

    loadvars_.ep_get_prices()

    # a handler that does not wait would return before the update is done
    assert finished.is_set()
    loadvars_.price_value_store.update.assert_called_once()


def test_combined_prices_are_recomputed_once_after_a_late_update_finished(optional_data):
    release = Event()
    optional_data.flexible_tariff_module = Mock(update=lambda: release.wait(10))
    optional_data.et_price_update_required.side_effect = [True, False, False, False]
    loadvars_ = loadvars.Loadvars()
    update_combined_prices = loadvars_.price_value_store.update

    loadvars_.ep_get_prices()
    assert update_combined_prices.call_count == 1

    loadvars_.ep_get_prices()
    assert update_combined_prices.call_count == 1

    release.set()
    _join_update_threads()
    loadvars_.ep_get_prices()
    assert update_combined_prices.call_count == 2

    loadvars_.ep_get_prices()
    assert update_combined_prices.call_count == 2
