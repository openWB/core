from datetime import timedelta
import datetime
from types import SimpleNamespace
from typing import Dict
from unittest.mock import Mock

import pytest

from control import data
from control.optional import Optional
from modules.common.store._tariff import PriceValueStore
from helpermodules import timecheck


# Default start timestamp for price generation
DEFAULT_START_TIMESTAMP = 1761127200  # 2025-10-22 12:00
EARLIER_START_TIMESTAMP = 1761124500  # 2025-10-22 11:15


def make_prices(count, step, base, start_timestamp=DEFAULT_START_TIMESTAMP):
    start = datetime.datetime.fromtimestamp(start_timestamp)
    # json.loads macht keys immer zu str
    return {
        str((start + timedelta(minutes=step * i)).timestamp()): base + i
        for i in range(count)
    }


@pytest.fixture(autouse=True)
def mock_data() -> None:
    data.data_init(Mock())
    data.data.optional_data = Optional()
    data.data.optional_data.grid_fee_module = Mock()
    data.data.optional_data.grid_fee_module.config = SimpleNamespace(
        configuration=SimpleNamespace(default_price=None, included_in_tariff=True)
    )
    data.data.optional_data.flexible_tariff_module = Mock()
    data.data.optional_data.flexible_tariff_module.config = SimpleNamespace(
        configuration=SimpleNamespace(default_price=None)
    )


@pytest.mark.parametrize(
    "flexible_tariff, grid_fee, includes_grid_fee, default_grid_fee_price, expected_prices",
    [
        pytest.param(
            make_prices(4, 15, 16),  # flexible_tariff: 4x15min
            make_prices(11, 5, 1),  # grid_fee: 11x5min
            None,  # included_in_tariff default True
            None,  # default_grid_fee_price not set, should use median of grid fee prices
            {
                1761127200: 11,
                1761127500: 12,
                1761127800: 13,
                1761128100: 15,
                1761128400: 16,
                1761128700: 17,
                1761129000: 19,
                1761129300: 20,
                1761129600: 21,
                1761129900: 23,
            },
            id="grid_fee_finer",
        ),
        pytest.param(
            make_prices(12, 5, 13),  # flexible_tariff: 12x5min,
            make_prices(5, 14, 10),  # grid_fee: 5x14min
            None,  # included_in_tariff default True
            None,  # default_grid_fee_price not set, should use median of grid fee prices
            {
                1761127200: 11,
                1761127500: 12,
                1761127800: 13,
                1761128040: 14,
                1761128100: 15,
                1761128400: 16,
                1761128700: 17,
                1761128880: 18,
                1761129000: 19,
                1761129300: 20,
                1761129600: 21,
                1761129720: 22,
                1761129900: 23,
                1761130200: 24,
                1761130500: 25,
            },
            id="flexible tariff finer",
        ),
        pytest.param(
            make_prices(5, 15, 13),  # flexible_tariff & grid_fee: 5x15min
            make_prices(5, 15, 10),
            None,  # included_in_tariff default True
            None,  # default_grid_fee_price not set, should use median of grid fee prices
            {
                1761127200: 11,
                1761128100: 13,
                1761129000: 15,
                1761129900: 17,
                1761130800: 19,
            },
            id="same resolution",
        ),
        pytest.param(
            make_prices(5, 15, 1),  # flexible_tariff & grid_fee: 5x15min
            make_prices(5, 15, 10),
            False,  # simply add grid fee prices to flexible tariff prices
            None,  # default_grid_fee_price not set, should use median of grid fee prices
            {
                1761127200: 11,
                1761128100: 13,
                1761129000: 15,
                1761129900: 17,
                1761130800: 19,
            },
            id="tariff not including grid fee raises by median grid fee",
        ),
        pytest.param(
            {DEFAULT_START_TIMESTAMP + step * 900: 10 for step in range(5)},
            {DEFAULT_START_TIMESTAMP + step * 900: 14 for step in range(5)},  # median 14
            True,
            10,  # default_grid_fee_price overrides median grid fee price of 14
            {
                1761128100: 14,
                1761127200: 14,
                1761129000: 14,
                1761129900: 14,
                1761130800: 14,
            },
            id="median 14 of grid fee prices overridden by default grid fee price 10",
        ),
    ],
)
def test_sum_prices(
    flexible_tariff: Dict[int, float],
    grid_fee: Dict[int, float],
    includes_grid_fee: bool,
    default_grid_fee_price: float,
    expected_prices: Dict[int, float],
):
    """
    It is expected that the flexible tariff contains a fix grid fee
    which is the median (the middle) of the distinct grid fee values.
    therefore the result is calculated like this:
        result = flexible_tariff_price + grid_fee_price - median_grid_fee
    """
    value_Store = PriceValueStore()
    data.data.optional_data.data.electricity_pricing.flexible_tariff.get.prices = (
        flexible_tariff
    )
    data.data.optional_data.data.electricity_pricing.grid_fee.get.prices = grid_fee
    data.data.optional_data.grid_fee_module.config.configuration.included_in_tariff = includes_grid_fee
    data.data.optional_data.grid_fee_module.config.configuration.default_price = default_grid_fee_price
    summed = value_Store.sum_prices()
    assert summed == expected_prices


def test_sum_prices_ignores_stale_grid_fee_when_provider_is_not_configured(monkeypatch):
    monkeypatch.setattr(
        timecheck, "create_timestamp",
        Mock(return_value=DEFAULT_START_TIMESTAMP)
    )
    optional_data = data.data.optional_data
    optional_data._grid_fee_module = None
    flexible_tariff_prices = {
        str(DEFAULT_START_TIMESTAMP): 0.0002856,
        str(DEFAULT_START_TIMESTAMP + 900): 0.0002877,
    }
    optional_data.data.electricity_pricing.flexible_tariff.get.prices = flexible_tariff_prices
    optional_data.data.electricity_pricing.grid_fee.get.prices = flexible_tariff_prices.copy()

    summed = PriceValueStore().sum_prices()

    assert summed == {
        DEFAULT_START_TIMESTAMP: 0.0002856,
        DEFAULT_START_TIMESTAMP + 900: 0.0002877,
    }


def test_sum_prices_is_empty_when_configured_tariff_has_no_valid_prices(monkeypatch):
    monkeypatch.setattr(timecheck, "create_timestamp", Mock(return_value=DEFAULT_START_TIMESTAMP))
    electricity_pricing = data.data.optional_data.data.electricity_pricing
    electricity_pricing.flexible_tariff.get.prices = {str(DEFAULT_START_TIMESTAMP - 3600): 0.0002856}
    electricity_pricing.grid_fee.get.prices = make_prices(4, 15, 1)

    assert PriceValueStore().sum_prices() == {}


def test_sum_prices_uses_grid_fee_when_no_tariff_is_configured(monkeypatch):
    monkeypatch.setattr(timecheck, "create_timestamp", Mock(return_value=DEFAULT_START_TIMESTAMP))
    optional_data = data.data.optional_data
    optional_data._flexible_tariff_module = None
    optional_data.data.electricity_pricing.grid_fee.get.prices = make_prices(2, 15, 1)

    assert PriceValueStore().sum_prices() == {DEFAULT_START_TIMESTAMP: 1, DEFAULT_START_TIMESTAMP + 900: 2}


@pytest.mark.parametrize(
    "flexible_tariff, grid_fee",
    [
        # Finer grid fee
        pytest.param(
            make_prices(4, 15, 16),
            make_prices(11, 5, 1),
            id="grid_fee_finer",
        ),
        # Finer flexible tariff
        pytest.param(
            make_prices(12, 5, 13),
            make_prices(5, 14, 10),
            id="flexible_tariff_finer",
        ),
        pytest.param(
            # flexible_tariff starting earlier than grid_fee
            make_prices(15, 5, 13, EARLIER_START_TIMESTAMP),
            make_prices(5, 14, 10, DEFAULT_START_TIMESTAMP),
            id="tariffs start earlier than current quarter hour",
        ),
        pytest.param(
            # grid fee 12x5min, starting earlier than flexible tariff
            make_prices(5, 14, 10, DEFAULT_START_TIMESTAMP),
            make_prices(15, 5, 13, EARLIER_START_TIMESTAMP),
            id="tariffs start earlier than current quarter hour",
        ),
        pytest.param(
            # grid fee and  flexible tariff  starting earlier than current quarter hour
            make_prices(15, 5, 13, EARLIER_START_TIMESTAMP),
            make_prices(15, 5, 10, EARLIER_START_TIMESTAMP),
            id="tariffs start earlier than current quarter hour",
        ),
    ],
)
def test_sum_prices_first_entry_starts_with_current_quarter_hour(
    flexible_tariff: Dict[int, float],
    grid_fee: Dict[int, float],
    monkeypatch,
):
    # Patch timecheck.create_timestamp at the location where it's used in _tariff.py
    monkeypatch.setattr(
        timecheck, "create_timestamp",
        Mock(return_value=DEFAULT_START_TIMESTAMP)
    )
    value_Store = PriceValueStore()
    data.data.optional_data.data.electricity_pricing.flexible_tariff.get.prices = (
        flexible_tariff
    )
    data.data.optional_data.data.electricity_pricing.grid_fee.get.prices = (
        grid_fee
    )
    summed = value_Store.sum_prices()

    assert len(summed) > 0

    # Get the first timestamp (smallest key)
    first_timestamp = int(min(summed.keys()))

    # The first entry should be greater than or equal to DEFAULT_START_TIMESTAMP
    # (since sum_prices filters prices >= first_timestamp from timecheck.create_timestamp())
    assert first_timestamp >= int(DEFAULT_START_TIMESTAMP)
