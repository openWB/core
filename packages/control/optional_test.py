from dataclasses import dataclass
from unittest.mock import Mock
import pytest
from helpermodules import timecheck
from control.optional import Optional
from modules.electricity_pricing.fixed_tariffs.fixed_price.config import FixedPriceTariff
from modules.electricity_pricing.flexible_tariffs.awattar.config import AwattarTariff
from modules.electricity_pricing.grid_fees.fixed_hours.config import FixedHoursGridFee
from modules.electricity_pricing.timebased_tariffs.fixed_hours.config import FixedHoursTariff


@dataclass
class _FakeForecastConfig:
    type: str = "fake"


def _fake_forecast_module(forecast_type: str = "fake") -> Mock:
    return Mock(config=_FakeForecastConfig(type=forecast_type))


ONE_HOUR_SECONDS = 3600
IGNORED = 0.0001
CHEAP = 0.0002
EXPENSIVE = 0.3000


@pytest.mark.no_mock_full_hour
@pytest.mark.parametrize(
    "granularity, now_ts, duration, remaining_time, price_list, expected_loading_hours",
    [
        pytest.param(
            "full_hour",
            1698228000,
            ONE_HOUR_SECONDS,
            3 * ONE_HOUR_SECONDS,
            {
                "1698224400": 0.00012499,
                "1698228000": 0.00011737999999999999,  # matching now
                "1698231600": 0.00011562000000000001,
                "1698235200": 0.00012447,  # last before plan target
                "1698238800": 0.00013813,
                "1698242400": 0.00014751,
                "1698246000": 0.00015372999999999998,
                "1698249600": 0.00015462,
                "1698253200": 0.00015771,
                "1698256800": 0.00013708,
                "1698260400": 0.00012355,
                "1698264000": 0.00012006,
                "1698267600": 0.00011279999999999999,
            },
            [1698231600],
            id="select single time slot of one hour length"
        ),
        pytest.param(
            "quarter_hour",
            1698226200,
            2 * ONE_HOUR_SECONDS,
            4 * ONE_HOUR_SECONDS,
            {
                # first hour
                "1698224400": IGNORED,
                "1698225300": IGNORED,
                "1698226200": EXPENSIVE,  # current quarter hour
                "1698227100": CHEAP,
                # second hour
                "1698228000": EXPENSIVE,
                "1698228900": EXPENSIVE,
                "1698229800": CHEAP,
                "1698230700": EXPENSIVE,
                # third hour
                "1698231600": CHEAP,
                "1698232500": CHEAP,
                "1698233400": CHEAP,
                "1698234300": EXPENSIVE,
                # fourth hour
                "1698235200": CHEAP,
                "1698236100": EXPENSIVE,
                "1698237000": EXPENSIVE,
                "1698237900": EXPENSIVE,
                # fifth hour
                "1698238800": CHEAP,
                "1698239700": CHEAP,  # last before plan target
                "1698240600": IGNORED,
                "1698241500": IGNORED,
            },
            [1698227100, 1698229800, 1698231600, 1698232500, 1698233400, 1698235200, 1698238800, 1698239700],
            id="select 8 time slots of 15 minutes lenght, include last before plan target"
        ),
        pytest.param(
            "quarter_hour",
            1698227100,
            2 * ONE_HOUR_SECONDS,
            4 * ONE_HOUR_SECONDS,
            {
                # first hour
                "1698224400": IGNORED,
                "1698225300": IGNORED,
                "1698226200": EXPENSIVE,
                "1698227100": CHEAP,  # current quarter hour
                # second hour
                "1698228000": EXPENSIVE,
                "1698228900": EXPENSIVE,
                "1698229800": CHEAP,
                "1698230700": EXPENSIVE,
                # third hour
                "1698231600": CHEAP,
                "1698232500": CHEAP,
                "1698233400": CHEAP,
                "1698234300": EXPENSIVE,
                # fourth hour
                "1698235200": CHEAP,
                "1698236100": EXPENSIVE,
                "1698237000": EXPENSIVE,
                "1698237900": EXPENSIVE,
                # fifth hour
                "1698238800": CHEAP,
                "1698239700": CHEAP,
                "1698240600": EXPENSIVE,  # last before plan target
                "1698241500": IGNORED,
            },
            [1698227100, 1698229800, 1698231600, 1698232500, 1698233400, 1698235200, 1698238800, 1698239700],
            id="select 8 time slots of 15 minutes lenght, include current quarter hour"
        ),
        pytest.param(
            "quarter_hour",
            1698227900,
            2 * ONE_HOUR_SECONDS,
            4 * ONE_HOUR_SECONDS,
            {
                # first hour
                "1698224400": IGNORED,
                "1698225300": IGNORED,
                "1698226200": EXPENSIVE,
                "1698227100": CHEAP,  # current quarert hour
                # second hour
                "1698228000": EXPENSIVE,
                "1698228900": EXPENSIVE,
                "1698229800": CHEAP,
                "1698230700": EXPENSIVE,
                # third hour
                "1698231600": CHEAP,
                "1698232500": CHEAP,
                "1698233400": CHEAP,
                "1698234300": EXPENSIVE,
                # fourth hour
                "1698235200": CHEAP,
                "1698236100": EXPENSIVE,
                "1698237000": EXPENSIVE,
                "1698237900": EXPENSIVE,
                # fifth hour
                "1698238800": CHEAP,
                "1698239700": CHEAP,
                "1698240600": EXPENSIVE,
                "1698241500": EXPENSIVE,  # last before plan target
                # sixth hour
                "1698242400": IGNORED,
                "1698243300": IGNORED,
            },
            [1698227100, 1698229800, 1698231600, 1698232500,
             1698233400, 1698235200, 1698238800, 1698239700, 1698241500],
            id="select additional if time elapsed in current slot makes selection too short"
        ),
        pytest.param(
            "quarter_hour",
            1698226600,
            2 * ONE_HOUR_SECONDS,
            4 * ONE_HOUR_SECONDS,
            {
                # first hour
                "1698224400": IGNORED,
                "1698225300": IGNORED,
                "1698226200": EXPENSIVE,  # current quarter hour
                "1698227100": CHEAP,
                # second hour
                "1698228000": EXPENSIVE,
                "1698228900": EXPENSIVE,
                "1698229800": CHEAP,
                "1698230700": EXPENSIVE,
                # third hour
                "1698231600": CHEAP,
                "1698232500": CHEAP,
                "1698233400": CHEAP,
                "1698234300": EXPENSIVE,
                # fourth hour
                "1698235200": CHEAP,
                "1698236100": EXPENSIVE,
                "1698237000": EXPENSIVE,
                "1698237900": EXPENSIVE,
                # fifth hour
                "1698238800": EXPENSIVE,
                "1698239700": EXPENSIVE,
                "1698240600": EXPENSIVE,  # last before plan target
                "1698241500": EXPENSIVE,
                # sixth hour
                "1698242400": IGNORED,
                "1698243300": IGNORED,
            },
            [1698227100, 1698229800, 1698231600, 1698232500, 1698233400, 1698235200,
             1698238800, 1698239700, 1698240600],
            id="order in time sequence equal prices"
        ),
        pytest.param(
            "quarter_hour",
            1698226600,
            2 * ONE_HOUR_SECONDS,
            4 * ONE_HOUR_SECONDS,
            {
                # first hour
                "1698224400": IGNORED,
                "1698225300": IGNORED,
                "1698226200": EXPENSIVE,  # current quarter hour
                "1698227100": .07,
                # second hour
                "1698228000": EXPENSIVE,
                "1698228900": .08,
                "1698229800": .05,
                "1698230700": .04,
                # third hour
                "1698231600": .03,
                "1698232500": .02,
                "1698233400": .01,
                "1698234300": EXPENSIVE,
                # fourth hour
                "1698235200": .04,
                "1698236100": EXPENSIVE,
                "1698237000": EXPENSIVE,
                "1698237900": EXPENSIVE,
                # fifth hour
                "1698238800": EXPENSIVE,
                "1698239700": EXPENSIVE,  # last before plan target
                "1698240600": EXPENSIVE,
                "1698241500": IGNORED,
            },
            [1698227100, 1698228900, 1698229800, 1698230700, 1698231600, 1698232500, 1698233400, 1698235200],
            id="order in time sequence reverse"
        ),
    ],
)
def test_ep_get_loading_hours(granularity,
                              now_ts,
                              duration,
                              remaining_time,
                              price_list,
                              expected_loading_hours,
                              monkeypatch):
    # setup
    opt = Optional()
    opt.data.electricity_pricing.get.prices = price_list
    opt.data.electricity_pricing.controllable = True
    monkeypatch.setattr(
        timecheck,
        "create_timestamp",
        Mock(return_value=now_ts)
    )

    # execution
    loading_hours = opt.ep_get_loading_hours({
        "chargeDuration": duration,
        "deadline": now_ts + remaining_time,
    })

    # evaluation
    assert loading_hours == expected_loading_hours


@pytest.mark.no_mock_full_hour
@pytest.mark.parametrize(
    "deadline_offset, expected_starts",
    [(0, [1698228900]), (0.1, [1698228900, 1698229800])],
)
def test_loading_hours_exclude_slot_starting_at_deadline(deadline_offset, expected_starts, monkeypatch):
    start = 1698226200
    opt = Optional()
    opt.data.electricity_pricing.controllable = True
    opt.data.electricity_pricing.get.prices = {
        str(start): 10,
        str(start + 900): 10,
        str(start + 1800): 10,
        str(start + 2700): 1,
        str(start + 3600): 0,
    }
    monkeypatch.setattr(timecheck, "create_timestamp", Mock(return_value=start + 0.1))

    hours = opt.ep_get_loading_hours({
        "deadline": start + 3600 + deadline_offset,
        "chargeDuration": 900,
    })

    assert hours == expected_starts


@pytest.mark.no_mock_full_hour
@pytest.mark.parametrize(
    "now_offset, deadline_offset, duration, expected_offsets",
    [
        (0, 2250, 1200, [900, 1800]),
        (450, 2250, 1600, [0, 900, 1800]),
        (450, 600, 150, [0]),
        (0, 1800, 900, [900]),
        (450, 450, 100, []),
    ],
)
def test_loading_hours_account_for_partial_slots(now_offset, deadline_offset, duration, expected_offsets, monkeypatch):
    start = 1698226200
    opt = Optional()
    opt.data.electricity_pricing.controllable = True
    opt.data.electricity_pricing.get.prices = {
        str(start): 3,
        str(start + 900): 2,
        str(start + 1800): 1,
        str(start + 2700): 0,
    }
    monkeypatch.setattr(timecheck, "create_timestamp", Mock(return_value=start + now_offset))

    hours = opt.ep_get_loading_hours({
        "deadline": start + deadline_offset,
        "chargeDuration": duration,
    })

    assert hours == [start + offset for offset in expected_offsets]


@pytest.mark.parametrize(
    "provider_available, current_price, max_price, expected",
    [
        pytest.param(True, 0.10, 0.15, True, id="price_below_max"),
        pytest.param(True, 0.15, 0.15, True, id="price_equal_max"),
        pytest.param(True, 0.20, 0.15, False, id="price_above_max"),
        pytest.param(False, None, 0.15, True, id="provider_not_available"),
    ]
)
def test_et_charging_allowed(monkeypatch, provider_available, current_price, max_price, expected):
    opt = Optional()
    opt.data.electricity_pricing.controllable = provider_available
    if provider_available:
        monkeypatch.setattr(opt, "ep_get_current_price", Mock(return_value=current_price))
    result = opt.ep_is_charging_allowed_price_threshold(max_price)
    assert result == expected


def test_et_charging_allowed_exception(monkeypatch):
    opt = Optional()
    opt.data.electricity_pricing.controllable = True
    monkeypatch.setattr(opt, "ep_get_current_price", Mock(side_effect=Exception))
    result = opt.ep_is_charging_allowed_price_threshold(0.15)
    assert result is False


@pytest.mark.parametrize(
    "now_ts, provider_available, price_list, selected_hours , expected",
    [
        pytest.param(
            1698224400, False, {}, [],
            False, id="no charge if provider not available"
        ),
        pytest.param(
            1698224400, True, {
                # first hour
                "1698224400": IGNORED,
                "1698225300": IGNORED,
                "1698226200": EXPENSIVE,
                "1698227100": CHEAP,  # current quarter hour
                # second hour
                "1698228000": EXPENSIVE,
                "1698228900": EXPENSIVE,
                "1698229800": CHEAP,
                "1698230700": EXPENSIVE,
                # third hour
                "1698231600": CHEAP,
                "1698232500": CHEAP,
                "1698233400": CHEAP,
                "1698234300": EXPENSIVE,
                # fourth hour
                "1698235200": CHEAP,
                "1698236100": EXPENSIVE,
                "1698237000": EXPENSIVE,
                "1698237900": EXPENSIVE,
                # fifth hour
                "1698238800": EXPENSIVE,
                "1698239700": EXPENSIVE,
                "1698240600": EXPENSIVE,  # last before plan target
                "1698241500": IGNORED, },
            [1698227100, 1698231600,  1698232500, 1698233400, 1698235200],
            False, id="no charge if provider available but before cheapest slot"
        ),
        pytest.param(
            1698224400, True, {
                # first hour
                "1698224400": IGNORED,
                "1698225300": IGNORED,
                "1698226200": EXPENSIVE,
                "1698227100": CHEAP,  # current quarter hour
                # second hour
                "1698228000": EXPENSIVE,
                "1698228900": EXPENSIVE,
                "1698229800": CHEAP,
                "1698230700": EXPENSIVE,
                # third hour
                "1698231600": CHEAP,
                "1698232500": CHEAP,
                "1698233400": CHEAP,
                "1698234300": EXPENSIVE,
                # fourth hour
                "1698235200": CHEAP,
                "1698236100": EXPENSIVE,
                "1698237000": EXPENSIVE,
                "1698237900": EXPENSIVE,
                # fifth hour
                "1698238800": EXPENSIVE,
                "1698239700": EXPENSIVE,
                "1698240600": EXPENSIVE,  # last before plan target
                "1698241500": IGNORED, }, [],
            False, id="no charge if provider no charge times list"
        ),
        pytest.param(
            1698224400, True, {
                # second hour
                "1698228000": EXPENSIVE,
                "1698228900": EXPENSIVE,
                "1698229800": CHEAP,
                "1698230700": EXPENSIVE,
                # third hour
                "1698231600": CHEAP,
                "1698232500": CHEAP,
                "1698233400": CHEAP,
                "1698234300": EXPENSIVE,
                # fourth hour
                "1698235200": CHEAP,
                "1698236100": EXPENSIVE,
                "1698237000": EXPENSIVE,
                "1698237900": EXPENSIVE,
                # fifth hour
                "1698238800": EXPENSIVE,
                "1698239700": EXPENSIVE,
                "1698240600": EXPENSIVE,  # last before plan target
                "1698241500": IGNORED, },
            [1698227100, 1698231600,  1698232500, 1698233400, 1698235200],
            False, id="no charge if current time in expensive hour"
        ),
        pytest.param(
            1698227100, True, {
                # first hour
                "1698227100": CHEAP,  # current quarter hour
                # second hour
                "1698228000": EXPENSIVE,
                "1698228900": EXPENSIVE,
                "1698229800": CHEAP,
                "1698230700": EXPENSIVE,
                # third hour
                "1698231600": CHEAP,
                "1698232500": CHEAP,
                "1698233400": CHEAP,
                "1698234300": EXPENSIVE,
                # fourth hour
                "1698235200": CHEAP,
                "1698236100": EXPENSIVE,
                "1698237000": EXPENSIVE,
                "1698237900": EXPENSIVE,
                # fifth hour
                "1698238800": EXPENSIVE,
                "1698239700": EXPENSIVE,
                "1698240600": EXPENSIVE,  # last before plan target
                "1698241500": IGNORED, },
            [1698227100, 1698231600,  1698232500, 1698233400, 1698235200],
            True, id="charge if provider available and matching time slot start"
        ),
        pytest.param(
            1698227100, True, {
                # first hour
                "1698227100": IGNORED,  # current quarter hour
                # second hour
                "1698228000": IGNORED,
                "1698228900": IGNORED,
                "1698229800": IGNORED,
                "1698230700": IGNORED,
                # third hour
                "1698231600": IGNORED,
                "1698232500": IGNORED,
                "1698233400": IGNORED,
                "1698234300": IGNORED,
                # fourth hour
                "1698235200": IGNORED,
                "1698236100": IGNORED,
                "1698237000": IGNORED,
                "1698237900": IGNORED,
                # fifth hour
                "1698238800": IGNORED,
                "1698239700": IGNORED,
                "1698240600": IGNORED,  # last before plan target
                "1698241500": IGNORED, },
            [1698227100, 1698231600,  1698232500, 1698233400, 1698235200],
            True, id="charge if provider available and matching time slot start"
        ),
    ]
)
def test_et_charging_available(now_ts, provider_available, price_list, selected_hours, expected, monkeypatch):
    monkeypatch.setattr(
        timecheck,
        "create_timestamp",
        Mock(return_value=now_ts)
    )
    opt = Optional()
    opt.data.electricity_pricing.get.prices = price_list
    opt.data.electricity_pricing.controllable = provider_available
    result = opt.ep_is_charging_allowed_hours_list(selected_hours)
    assert result == expected


def test_et_charging_available_exception(monkeypatch):
    opt = Optional()
    opt.data.electricity_pricing.controllable = True

    opt.data.electricity_pricing.get.prices = {}  # empty prices list raises exception
    result = opt.ep_is_charging_allowed_hours_list([])
    assert result is False


@pytest.mark.parametrize(
    "flexible_tariff, grid_fee, current_timestamp, expected",
    [
        pytest.param(
            {"prices": {}, "next_query_time": None},
            {"prices": {}, "next_query_time": None},
            1698224400, True,
            id="update_required_when_no_prices"
        ),
        pytest.param(
            {"prices": {"1698224400": 0.1, "1698228000": 0.2}, "next_query_time": 1698310800},
            {"prices": {}, "next_query_time": None},
            1698224400, False,
            id="no_update_required_when_next_query_time_not_reached"
        ),
        pytest.param(
            {"prices": {"1698224400": 0.1, "1698228000": 0.2}, "next_query_time": 1698224000},
            {"prices": {}, "next_query_time": None},
            1698310800, True,
            id="update_required_when_next_query_time_passed"
        ),
        pytest.param(
            {"prices": {"1609459200": 0.1, "1609462800": 0.2}, "next_query_time": None},
            {"prices": {}, "next_query_time": None},
            1698224400, True,
            id="update_required_when_prices_from_yesterday"
        ),
    ]
)
def test_et_price_update_required(monkeypatch, flexible_tariff, grid_fee, current_timestamp, expected):
    # setup
    opt = Optional()
    opt._flexible_tariff_module = Mock()
    opt._grid_fee_module = None
    opt.data.electricity_pricing.get.prices = flexible_tariff["prices"]
    opt.data.electricity_pricing.flexible_tariff.get.prices = flexible_tariff["prices"]
    opt.data.electricity_pricing.flexible_tariff.get.next_query_time = flexible_tariff["next_query_time"]
    opt.data.electricity_pricing.grid_fee = None

    monkeypatch.setattr(timecheck, "create_timestamp", Mock(return_value=current_timestamp))

    # execution
    result = opt.et_price_update_required()

    # evaluation
    assert result == expected


class TestForecastModule:
    def _configured_opt(self) -> Optional:
        opt = Optional()
        opt.forecast_module = _fake_forecast_module("forecast_solar")
        opt.data.forecast.get.values = {"1": 1.0}
        opt.data.forecast.get.today_kwh = 5.0
        return opt

    def test_selecting_none_clears_configured_and_data(self):
        opt = self._configured_opt()

        opt.forecast_module = None

        assert opt.data.forecast.configured is False
        assert opt.data.forecast.provider is None
        assert opt.data.forecast.get.values == {}
        assert opt.data.forecast.get.today_kwh == 0.0

    def test_switching_provider_clears_old_data(self):
        opt = self._configured_opt()

        opt.forecast_module = _fake_forecast_module("open_meteo")

        assert opt.data.forecast.configured is True
        assert opt.data.forecast.get.values == {}
        assert opt.data.forecast.get.today_kwh == 0.0

    def test_same_provider_config_keeps_data(self):
        opt = self._configured_opt()

        opt.forecast_module = _fake_forecast_module("forecast_solar")

        assert opt.data.forecast.get.values == {"1": 1.0}
        assert opt.data.forecast.get.today_kwh == 5.0


@pytest.mark.parametrize(
    "source, prices, now_ts, expected",
    [
        pytest.param("pv", {"100": 0.1, "200": 0.2, "300": 0.3}, 250, 0.2, id="pv_latest_slot_not_after_now"),
        pytest.param("bat", {"100": 0.1, "200": 0.2}, 100, 0.1, id="bat_slot_starts_now"),
        pytest.param("pv", {"300": 0.3}, 250, 0.00015, id="pv_only_future_slots_falls_back"),
        pytest.param("bat", {}, 250, 0.0002, id="bat_no_prices_falls_back"),
        pytest.param("feed_in", {"100": 0.00008, "200": 0.0001}, 150, 0.00008, id="feed_in_slot"),
        pytest.param("feed_in", {}, 150, 0.00008, id="feed_in_no_prices_falls_back"),
    ]
)
def test_get_current_price_source(monkeypatch, source, prices, now_ts, expected):
    opt = Optional()
    getattr(opt.data.electricity_pricing, f"{source}_price").get.prices = prices
    monkeypatch.setattr(timecheck, "create_timestamp", Mock(return_value=now_ts))

    assert opt.get_current_price(source) == expected


@pytest.mark.parametrize("has_provider, expected", [
    pytest.param(True, 0.123, id="tariff_price"),
    pytest.param(False, 0.0003, id="no_provider_falls_back"),
])
def test_get_current_price_grid(monkeypatch, has_provider, expected):
    opt = Optional()
    if has_provider:
        monkeypatch.setattr(opt, "ep_get_current_price", Mock(return_value=0.123))

    assert opt.get_current_price("grid") == expected


@pytest.mark.parametrize("source", ["pv_price", "bat_price", "feed_in_price", "cp_price"])
def test_et_price_update_required_for_source_price_without_tariff(monkeypatch, source):
    opt = Optional()
    setattr(opt, f"_{source}_module", Mock())
    getattr(opt.data.electricity_pricing, source).get.next_query_time = 100
    monkeypatch.setattr(timecheck, "create_timestamp", Mock(return_value=200))

    assert opt.et_price_update_required() is True


@pytest.mark.parametrize(
    "source", ["pv_price", "bat_price", "feed_in_price", "cp_price", "flexible_tariff", "grid_fee"])
def test_et_price_update_required_on_force_update(monkeypatch, source):
    opt = Optional()
    setattr(opt, f"_{source}_module", Mock())
    getattr(opt.data.electricity_pricing, source).get.next_query_time = 1000
    getattr(opt.data.electricity_pricing, source).get.force_update = True
    opt.data.electricity_pricing.get.prices = {"1": 0.1}
    monkeypatch.setattr(timecheck, "create_timestamp", Mock(return_value=100))

    assert opt.et_price_update_required() is True


def _optional_with_tariff(config) -> Optional:
    opt = Optional()
    opt._flexible_tariff_module = Mock(config=config)
    opt._set_ep_configured()
    return opt


@pytest.mark.parametrize("config, expected_controllable", [
    pytest.param(FixedPriceTariff(), False, id="fixed_price_does_not_enable_price_based_charging"),
    pytest.param(FixedHoursTariff(), True, id="time_dependent_enables_price_based_charging"),
    pytest.param(AwattarTariff(), True, id="dynamic_enables_price_based_charging"),
])
def test_controllable_depends_on_price_type_of_tariff(config, expected_controllable):
    opt = _optional_with_tariff(config)

    assert opt.data.electricity_pricing.configured is True
    assert opt.data.electricity_pricing.controllable is expected_controllable


def test_grid_fee_enables_price_based_charging_even_with_fixed_tariff():
    opt = _optional_with_tariff(FixedPriceTariff())
    opt._grid_fee_module = Mock(config=FixedHoursGridFee())
    opt._set_ep_configured()

    assert opt.data.electricity_pricing.controllable is True


def test_no_provider_is_neither_configured_nor_controllable():
    opt = Optional()
    opt._set_ep_configured()

    assert opt.data.electricity_pricing.configured is False
    assert opt.data.electricity_pricing.controllable is False


def test_fixed_tariff_does_not_limit_price_based_charging():
    opt = _optional_with_tariff(FixedPriceTariff())
    opt.data.electricity_pricing.get.prices = {"100": 0.0009}  # viel teurer als jede Preisgrenze

    assert opt.ep_is_charging_allowed_price_threshold(0.0002) is True
    assert opt.ep_is_charging_allowed_hours_list([]) is False  # ohne Anbieter wird kein Zeitslot ausgewählt


def test_fixed_tariff_prices_are_still_fetched_and_used(monkeypatch):
    opt = _optional_with_tariff(FixedPriceTariff())
    opt.data.electricity_pricing.flexible_tariff.get.next_query_time = None
    opt.data.electricity_pricing.get.prices = {"100": 0.00027, "200": 0.00027}
    monkeypatch.setattr(timecheck, "create_timestamp", Mock(return_value=150))

    assert opt.et_price_update_required() is True
    assert opt.ep_get_current_price() == 0.00027
    assert opt.get_current_price("grid") == 0.00027


@pytest.mark.parametrize("source", ["pv_price", "bat_price", "feed_in_price", "cp_price"])
def test_remove_outdated_prices_of_source_price_without_tariff(monkeypatch, caplog, source):
    """PV-, Speicher- und Einspeisepreis werden auch ohne Stromtarif und Netzentgelte bereinigt."""
    opt = Optional()
    setattr(opt, f"_{source}_module", Mock())
    getattr(opt.data.electricity_pricing, source).get.prices = {"100": 0.1, "200": 0.2, "300": 0.3}
    monkeypatch.setattr(timecheck, "create_timestamp", Mock(return_value=250))
    pub = Mock()
    monkeypatch.setattr("control.optional.Pub", Mock(return_value=pub))

    opt.remove_outdated_prices()

    pub.pub.assert_called_once_with(f"openWB/set/optional/ep/{source}/get/prices", {200: 0.2, 300: 0.3})
    assert "Fehler beim Entfernen" not in caplog.text


class TestForecastGetCurrentValue:
    def test_returns_closest_past_or_current_value(self, monkeypatch):
        opt = Optional()
        opt.data.forecast.get.today_values = {"100": 1.0, "200": 2.0, "300": 3.0}
        monkeypatch.setattr(timecheck, "create_timestamp", Mock(return_value=250))

        assert opt.forecast_get_current_value() == 2.0

    def test_returns_none_when_today_values_empty(self):
        opt = Optional()
        opt.data.forecast.get.today_values = {}

        assert opt.forecast_get_current_value() is None

    def test_returns_none_when_all_timestamps_are_in_the_future(self, monkeypatch):
        opt = Optional()
        opt.data.forecast.get.today_values = {"100": 1.0, "200": 2.0}
        monkeypatch.setattr(timecheck, "create_timestamp", Mock(return_value=50))

        assert opt.forecast_get_current_value() is None
