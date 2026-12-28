from datetime import datetime, timezone
from typing import Dict
from unittest.mock import MagicMock

import pytest

from modules.common.tariff_errors import PermanentTariffError
from modules.electricity_pricing.flexible_tariffs.octopusenergy import tariff
from modules.electricity_pricing.flexible_tariffs.octopusenergy.tariff import build_tariff_state, OctopusEnergyApiError


TEST_DATA = {'data': {'account': {'property': {'electricityMalos': [
    {'agreements': [{'id': 1,
                     'unitRateInformation': {'__typename': 'TimeOfUseProductUnitRateInformation',
                                             'rates': [{'latestGrossUnitRateCentsPerKwh': '20',
                                                        'timeslotActivationRules': [{'activeFromTime': '00:00:00',
                                                                                     'activeToTime': '05:00:00'}],
                                                        'timeslotName': 'GO'},
                                                       {'latestGrossUnitRateCentsPerKwh': '30',
                                                        'timeslotActivationRules': [{'activeFromTime': '05:00:00',
                                                                                     'activeToTime': '00:00:00'}],
                                                        'timeslotName': 'STANDARD'}]},
                     'validFrom': '2026-01-06T23:00:00+00:00',
                     'validTo': '2027-01-06T23:00:00+00:00'},
                    {'id': 2,
                     'unitRateInformation': {'__typename': 'SimpleProductUnitRateInformation',
                                             'latestGrossUnitRateCentsPerKwh': '26'},
                     'validFrom': '2026-01-01T23:00:00+00:00',
                     'validTo': '2026-01-06T23:00:00+00:00'}]}]}}}}

EXPECTED_PRICES_SUMMER_TIME = {'1775131200': 0.0003,  # 2026-04-02 14:00
                               '1775134800': 0.0003,  # 2026-04-02 15:00
                               '1775138400': 0.0003,  # 2026-04-02 16:00
                               '1775142000': 0.0003,  # 2026-04-02 17:00
                               '1775145600': 0.0003,  # 2026-04-02 18:00
                               '1775149200': 0.0003,  # 2026-04-02 19:00
                               '1775152800': 0.0003,  # 2026-04-02 20:00
                               '1775156400': 0.0003,  # 2026-04-02 21:00
                               '1775160000': 0.0003,  # 2026-04-02 22:00
                               '1775163600': 0.0003,  # 2026-04-02 23:00
                               '1775167200': 0.0002,  # 2026-04-03 00:00
                               '1775170800': 0.0002,  # 2026-04-03 01:00
                               '1775174400': 0.0002,  # 2026-04-03 02:00
                               '1775178000': 0.0002,  # 2026-04-03 03:00
                               '1775181600': 0.0002,  # 2026-04-03 04:00
                               '1775185200': 0.0003,  # 2026-04-03 05:00
                               '1775188800': 0.0003,  # 2026-04-03 06:00
                               '1775192400': 0.0003,  # 2026-04-03 07:00
                               '1775196000': 0.0003,  # 2026-04-03 08:00
                               '1775199600': 0.0003,  # 2026-04-03 09:00
                               '1775203200': 0.0003,  # 2026-04-03 10:00
                               '1775206800': 0.0003,  # 2026-04-03 11:00
                               '1775210400': 0.0003,  # 2026-04-03 12:00
                               '1775214000': 0.0003,  # 2026-04-03 13:00
                               '1775217600': 0.0003,  # 2026-04-03 14:00
                               '1775221200': 0.0003,  # 2026-04-03 15:00
                               '1775224800': 0.0003,  # 2026-04-03 16:00
                               '1775228400': 0.0003}  # 2026-04-03 17:00

EXPECTED_PRICES_WINTER_TIME = {'1793624400': 0.0003,  # 2026-11-02 14:00
                               '1793628000': 0.0003,  # 2026-11-02 15:00
                               '1793631600': 0.0003,  # 2026-11-02 16:00
                               '1793635200': 0.0003,  # 2026-11-02 17:00
                               '1793638800': 0.0003,  # 2026-11-02 18:00
                               '1793642400': 0.0003,  # 2026-11-02 19:00
                               '1793646000': 0.0003,  # 2026-11-02 20:00
                               '1793649600': 0.0003,  # 2026-11-02 21:00
                               '1793653200': 0.0003,  # 2026-11-02 22:00
                               '1793656800': 0.0003,  # 2026-11-02 23:00
                               '1793660400': 0.0002,  # 2026-11-03 00:00
                               '1793664000': 0.0002,  # 2026-11-03 01:00
                               '1793667600': 0.0002,  # 2026-11-03 02:00
                               '1793671200': 0.0002,  # 2026-11-03 03:00
                               '1793674800': 0.0002,  # 2026-11-03 04:00
                               '1793678400': 0.0003,  # 2026-11-03 05:00
                               '1793682000': 0.0003,  # 2026-11-03 06:00
                               '1793685600': 0.0003,  # 2026-11-03 07:00
                               '1793689200': 0.0003,  # 2026-11-03 08:00
                               '1793692800': 0.0003,  # 2026-11-03 09:00
                               '1793696400': 0.0003,  # 2026-11-03 10:00
                               '1793700000': 0.0003,  # 2026-11-03 11:00
                               '1793703600': 0.0003,  # 2026-11-03 12:00
                               '1793707200': 0.0003,  # 2026-11-03 13:00
                               '1793710800': 0.0003,  # 2026-11-03 14:00
                               '1793714400': 0.0003,  # 2026-11-03 15:00
                               '1793718000': 0.0003,  # 2026-11-03 16:00
                               '1793721600': 0.0003}  # 2026-11-03 17:00


@pytest.mark.parametrize(
    "now, expected_prices",
    [
        # 2 Stunden früher wegen UTC
        pytest.param(datetime(2026, 4, 2, 12, 3, 0, tzinfo=timezone.utc), EXPECTED_PRICES_SUMMER_TIME),
        # 1 Stunde früher wegen UTC
        pytest.param(datetime(2026, 11, 2, 13, 3, 0, tzinfo=timezone.utc), EXPECTED_PRICES_WINTER_TIME)
    ])
def test_build_tariff_state(now: datetime, expected_prices: Dict[str, float], monkeypatch):
    # setup
    datetime_mock = MagicMock(wraps=datetime)
    datetime_mock.now.return_value = now
    monkeypatch.setattr(tariff, "datetime", datetime_mock)

    # execution
    prices = build_tariff_state(TEST_DATA["data"])

    # assert
    assert prices == expected_prices


ALL_DAY_RATE = {
    '__typename': 'TimeOfUseProductUnitRateInformation',
    'rates': [{
        'latestGrossUnitRateCentsPerKwh': '20',
        'timeslotActivationRules': [{'activeFromTime': '00:00:00', 'activeToTime': '00:00:00'}],
        'timeslotName': 'STANDARD',
    }],
}


def test_build_tariff_state_all_day_slot_with_equal_bounds(monkeypatch):
    data = {'account': {'property': {'electricityMalos': [{'agreements': [
        {'id': 1,
         'unitRateInformation': ALL_DAY_RATE,
         'validFrom': '2026-01-01T00:00:00+00:00',
         'validTo': None}]}]}}}
    datetime_mock = MagicMock(wraps=datetime)
    datetime_mock.now.return_value = datetime(2026, 11, 2, 13, 3, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(tariff, "datetime", datetime_mock)

    prices = build_tariff_state(data)

    assert len(prices) == 28
    assert all(price == pytest.approx(0.0002) for price in prices.values())


def test_build_tariff_state_prefers_unit_rate_forecast_for_dynamic_tariffs(monkeypatch):
    data = {'account': {'property': {'electricityMalos': [{'agreements': [
        {'id': 1,
         'unitRateInformation': ALL_DAY_RATE,
         'unitRateForecast': [
             {'validFrom': '2026-11-02T12:00:00+00:00', 'validTo': '2026-11-02T13:00:00+00:00',
              'unitRateInformation': {'__typename': 'SimpleProductUnitRateInformation',
                                      'latestGrossUnitRateCentsPerKwh': '40'}},
             {'validFrom': '2026-11-02T13:00:00+00:00', 'validTo': '2026-11-02T14:00:00+00:00',
              'unitRateInformation': {'__typename': 'SimpleProductUnitRateInformation',
                                      'latestGrossUnitRateCentsPerKwh': '80'}},
         ],
         'validFrom': '2026-01-01T00:00:00+00:00',
         'validTo': None}]}]}}}
    datetime_mock = MagicMock(wraps=datetime)
    datetime_mock.now.return_value = datetime(2026, 11, 2, 12, 3, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(tariff, "datetime", datetime_mock)

    prices = build_tariff_state(data)

    assert prices['1793620800'] == pytest.approx(0.0004)  # 2026-11-02 12:03 UTC, first forecast interval (40 ct)
    assert prices['1793624400'] == pytest.approx(0.0008)  # 2026-11-02 13:03 UTC, second forecast interval (80 ct)


def test_build_tariff_state_keeps_the_forecast_until_the_end_of_tomorrow(monkeypatch):
    # früher endete alles 28 Stunden nach dem Abruf, dann fehlte der Abend von morgen
    def hour(start: str, end: str, rate: str) -> dict:
        return {'validFrom': start, 'validTo': end,
                'unitRateInformation': {'__typename': 'SimpleProductUnitRateInformation',
                                        'latestGrossUnitRateCentsPerKwh': rate}}

    data = {'account': {'property': {'electricityMalos': [{'agreements': [
        {'id': 1,
         'unitRateInformation': ALL_DAY_RATE,
         'unitRateForecast': [
             hour('2026-11-02T12:00:00+00:00', '2026-11-02T13:00:00+00:00', '10'),
             # morgen 22:00 UTC = 23:00 Uhr, mehr als 28 Stunden nach dem Abruf, aber noch morgen
             hour('2026-11-03T22:00:00+00:00', '2026-11-03T23:00:00+00:00', '20'),
             # ab Mitternacht übermorgen gehört nicht mehr dazu
             hour('2026-11-03T23:00:00+00:00', '2026-11-04T00:00:00+00:00', '30'),
         ],
         'validFrom': '2026-01-01T00:00:00+00:00',
         'validTo': None}]}]}}}
    datetime_mock = MagicMock(wraps=datetime)
    datetime_mock.now.return_value = datetime(2026, 11, 2, 12, 3, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(tariff, "datetime", datetime_mock)

    prices = build_tariff_state(data)

    assert prices[str(int(datetime(2026, 11, 3, 22, 0, tzinfo=timezone.utc).timestamp()))] == pytest.approx(0.0002)
    assert str(int(datetime(2026, 11, 3, 23, 0, tzinfo=timezone.utc).timestamp())) not in prices


def test_build_tariff_state_keeps_forecasts_own_quarter_hour_resolution(monkeypatch):
    def quarter_hour(minute: int, rate: str) -> dict:
        start = f"2026-11-02T12:{minute:02d}:00+00:00"
        end = f"2026-11-02T12:{minute + 15:02d}:00+00:00" if minute < 45 else "2026-11-02T13:00:00+00:00"
        return {'validFrom': start, 'validTo': end,
                'unitRateInformation': {'__typename': 'SimpleProductUnitRateInformation',
                                        'latestGrossUnitRateCentsPerKwh': rate}}

    data = {'account': {'property': {'electricityMalos': [{'agreements': [
        {'id': 1,
         'unitRateInformation': ALL_DAY_RATE,
         'unitRateForecast': [quarter_hour(0, '10'), quarter_hour(15, '20'),
                              quarter_hour(30, '30'), quarter_hour(45, '40')],
         'validFrom': '2026-01-01T00:00:00+00:00',
         'validTo': None}]}]}}}
    datetime_mock = MagicMock(wraps=datetime)
    datetime_mock.now.return_value = datetime(2026, 11, 2, 12, 0, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(tariff, "datetime", datetime_mock)

    prices = build_tariff_state(data)

    assert prices['1793620800'] == pytest.approx(0.0001)  # 12:00 UTC
    assert prices['1793621700'] == pytest.approx(0.0002)  # 12:15 UTC
    assert prices['1793622600'] == pytest.approx(0.0003)  # 12:30 UTC
    assert prices['1793623500'] == pytest.approx(0.0004)  # 12:45 UTC


def test_build_tariff_state_fills_gap_between_forecast_entries(monkeypatch):
    data = {'account': {'property': {'electricityMalos': [{'agreements': [
        {'id': 1,
         'unitRateInformation': ALL_DAY_RATE,
         'unitRateForecast': [
             {'validFrom': '2026-11-02T12:00:00+00:00', 'validTo': '2026-11-02T13:00:00+00:00',
              'unitRateInformation': {'__typename': 'SimpleProductUnitRateInformation',
                                      'latestGrossUnitRateCentsPerKwh': '10'}},
             # Lücke 13:00-15:00 Uhr, keine Forecast-Daten dafür
             {'validFrom': '2026-11-02T15:00:00+00:00', 'validTo': '2026-11-02T16:00:00+00:00',
              'unitRateInformation': {'__typename': 'SimpleProductUnitRateInformation',
                                      'latestGrossUnitRateCentsPerKwh': '90'}},
         ],
         'validFrom': '2026-01-01T00:00:00+00:00',
         'validTo': None}]}]}}}
    datetime_mock = MagicMock(wraps=datetime)
    datetime_mock.now.return_value = datetime(2026, 11, 2, 12, 0, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(tariff, "datetime", datetime_mock)

    prices = build_tariff_state(data)

    assert prices['1793624400'] == pytest.approx(0.0002)  # 13:00 UTC, gap filled from unitRateInformation
    assert prices['1793628000'] == pytest.approx(0.0002)  # 14:00 UTC, gap filled from unitRateInformation


def test_build_tariff_state_does_not_fill_placeholder_after_the_end_of_the_forecast(monkeypatch):
    data = {'account': {'property': {'electricityMalos': [{'agreements': [
        {'id': 1,
         'unitRateInformation': ALL_DAY_RATE,
         'unitRateForecast': [
             {'validFrom': '2026-11-02T12:00:00+00:00', 'validTo': '2026-11-02T13:00:00+00:00',
              'unitRateInformation': {'__typename': 'SimpleProductUnitRateInformation',
                                      'latestGrossUnitRateCentsPerKwh': '40'}},
             {'validFrom': '2026-11-02T13:00:00+00:00', 'validTo': '2026-11-02T14:00:00+00:00',
              'unitRateInformation': {'__typename': 'SimpleProductUnitRateInformation',
                                      'latestGrossUnitRateCentsPerKwh': '80'}},
         ],
         'validFrom': '2026-01-01T00:00:00+00:00',
         'validTo': None}]}]}}}
    datetime_mock = MagicMock(wraps=datetime)
    datetime_mock.now.return_value = datetime(2026, 11, 2, 12, 3, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(tariff, "datetime", datetime_mock)

    prices = build_tariff_state(data)

    assert list(prices) == ['1793620800', '1793624400']


def test_build_tariff_state_ignores_future_open_ended_agreement(monkeypatch):
    data = {'account': {'property': {'electricityMalos': [{'agreements': [
        {'id': 2,
         'unitRateInformation': ALL_DAY_RATE,
         'unitRateForecast': [],
         'validFrom': '2026-12-31T23:00:00+00:00',
         'validTo': None},
        {'id': 1,
         'unitRateInformation': ALL_DAY_RATE,
         'unitRateForecast': [
             {'validFrom': '2026-11-02T12:00:00+00:00', 'validTo': '2026-11-02T13:00:00+00:00',
              'unitRateInformation': {'__typename': 'SimpleProductUnitRateInformation',
                                      'latestGrossUnitRateCentsPerKwh': '40'}}],
         'validFrom': '2026-01-01T00:00:00+00:00',
         'validTo': '2026-12-31T23:00:00+00:00'}]}]}}}
    datetime_mock = MagicMock(wraps=datetime)
    datetime_mock.now.return_value = datetime(2026, 11, 2, 12, 3, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(tariff, "datetime", datetime_mock)

    prices = build_tariff_state(data)

    assert list(prices) == ['1793620800']


@pytest.mark.parametrize("reverse", [False, True])
def test_build_tariff_state_agreement_change_belongs_to_the_following_agreement(reverse: bool, monkeypatch):
    agreements = [
        {'id': 1,
         'unitRateInformation': {'__typename': 'SimpleProductUnitRateInformation',
                                 'latestGrossUnitRateCentsPerKwh': '30'},
         'validFrom': '2026-01-01T23:00:00+00:00',
         'validTo': '2026-11-02T14:00:00+00:00'},
        {'id': 2,
         'unitRateInformation': {'__typename': 'SimpleProductUnitRateInformation',
                                 'latestGrossUnitRateCentsPerKwh': '20'},
         'validFrom': '2026-11-02T14:00:00+00:00',
         'validTo': None}]
    if reverse:
        agreements.reverse()
    datetime_mock = MagicMock(wraps=datetime)
    datetime_mock.now.return_value = datetime(2026, 11, 2, 12, 0, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(tariff, "datetime", datetime_mock)

    prices = build_tariff_state({'account': {'property': {'electricityMalos': [{'agreements': agreements}]}}})

    assert prices['1793620800'] == pytest.approx(0.0003)  # 12:00 UTC, old agreement
    assert prices['1793624400'] == pytest.approx(0.0003)  # 13:00 UTC, old agreement
    assert prices['1793628000'] == pytest.approx(0.0002)  # 14:00 UTC, changeover belongs to the new agreement


def test_build_tariff_state_does_not_fill_placeholder_when_the_forecast_is_expired(monkeypatch):
    data = {'account': {'property': {'electricityMalos': [{'agreements': [
        {'id': 1,
         'unitRateInformation': ALL_DAY_RATE,
         'unitRateForecast': [
             {'validFrom': '2026-11-02T10:00:00+00:00', 'validTo': '2026-11-02T11:00:00+00:00',
              'unitRateInformation': {'__typename': 'SimpleProductUnitRateInformation',
                                      'latestGrossUnitRateCentsPerKwh': '40'}}],
         'validFrom': '2026-01-01T00:00:00+00:00',
         'validTo': None}]}]}}}
    datetime_mock = MagicMock(wraps=datetime)
    datetime_mock.now.return_value = datetime(2026, 11, 2, 12, 3, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(tariff, "datetime", datetime_mock)

    assert build_tariff_state(data) == {}


# --- Zusätzliche Tests für die Fehlerbehandlung bei fehlenden/kaputten API-Daten ---

def test_build_tariff_state_raises_on_missing_property():
    # setup: 'property' ist None, z.B. wenn die API keine gültige Property zurückgibt
    data = {'account': {'property': None}}

    # execution & assert
    with pytest.raises(OctopusEnergyApiError, match="Property"):
        build_tariff_state(data)


def test_build_tariff_state_raises_on_missing_account():
    # setup: 'account' fehlt komplett in der Antwort
    data = {}

    # execution & assert
    with pytest.raises(OctopusEnergyApiError, match="Property"):
        build_tariff_state(data)


def test_build_tariff_state_raises_on_empty_malos():
    # setup: 'electricityMalos' ist leer, z.B. Zählpunkt noch nicht verknüpft
    data = {'account': {'property': {'electricityMalos': []}}}

    # execution & assert
    with pytest.raises(OctopusEnergyApiError, match="electricityMalos"):
        build_tariff_state(data)


def test_graphql_request_raises_on_graphql_errors(monkeypatch):
    # setup: HTTP 200, aber GraphQL liefert ein 'errors'-Array statt 'data'
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "errors": [{"message": "Invalid data.", "extensions": {"errorCode": "KT-CT-1138"}}]
    }
    mock_session = MagicMock()
    mock_session.post.return_value = mock_response
    monkeypatch.setattr(tariff.req, "get_http_session", lambda: mock_session)

    # execution & assert: falsche Zugangsdaten bei der Anmeldung sind ein dauerhafter Fehler
    with pytest.raises(PermanentTariffError, match="Invalid data"):
        tariff.OctopusEnergyClient(email="test@example.com", password="secret")


def test_temporary_error_during_the_login_is_not_permanent(monkeypatch):
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "errors": [{"message": "Temporary error occurred.", "extensions": {"errorCode": "KT-CT-3956"}}]
    }
    mock_session = MagicMock()
    mock_session.post.return_value = mock_response
    monkeypatch.setattr(tariff.req, "get_http_session", lambda: mock_session)

    with pytest.raises(OctopusEnergyApiError, match="Temporary error") as error:
        tariff.OctopusEnergyClient(email="test@example.com", password="secret")

    assert not isinstance(error.value, PermanentTariffError)


def test_graphql_request_raises_on_missing_data_field(monkeypatch):
    # setup: HTTP 200, aber weder 'data' noch 'errors' im Body (unerwartetes Format)
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {}
    mock_session = MagicMock()
    mock_session.post.return_value = mock_response
    monkeypatch.setattr(tariff.req, "get_http_session", lambda: mock_session)

    # execution & assert
    with pytest.raises(OctopusEnergyApiError, match="data"):
        tariff.OctopusEnergyClient(email="test@example.com", password="secret")
