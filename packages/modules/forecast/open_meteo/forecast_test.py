from datetime import datetime, timedelta
from unittest.mock import Mock
from zoneinfo import ZoneInfo

from modules.common import req
from modules.forecast.open_meteo import forecast
from modules.forecast.open_meteo.config import OpenMeteoForecastConfiguration


def test_horizon_covers_full_day_after_tomorrow_from_last_daily_fetch():
    # bei Abruf um 20 Uhr muss "übermorgen" (= "morgen" direkt nach Mitternacht, vor dem ersten
    # Abruf des neuen Tages um 5 Uhr) noch vollständig enthalten sein
    assert forecast.OPEN_METEO_FORECAST_HOURS >= 52


def test_fetch_forecast_respects_horizon(monkeypatch):
    start = datetime(2026, 10, 20, 0, 0, 0)
    hours = forecast.OPEN_METEO_FORECAST_HOURS + 12
    times = [(start + timedelta(hours=i)).isoformat() for i in range(hours)]
    radiation = [100.0] * hours
    response = Mock()
    response.json.return_value = {"hourly": {"time": times, "global_tilted_irradiance": radiation}}
    session = Mock()
    session.get.return_value = response
    monkeypatch.setattr(req, "get_http_session", Mock(return_value=session))

    config = OpenMeteoForecastConfiguration(
        latitude=50.0, longitude=10.0, timezone="Europe/Berlin",
        strings=[{"name": None, "peak_power_kw": 5.0, "tilt": 30.0, "azimuth": 180.0}],
    )

    values, _ = forecast.fetch_forecast(config)

    assert len(values) == forecast.OPEN_METEO_FORECAST_HOURS


def _fetch(monkeypatch, times, radiation):
    response = Mock()
    response.json.return_value = {"hourly": {"time": times, "global_tilted_irradiance": radiation}}
    session = Mock()
    session.get.return_value = response
    monkeypatch.setattr(req, "get_http_session", Mock(return_value=session))
    config = OpenMeteoForecastConfiguration(
        latitude=51.5, longitude=7.2, timezone="Europe/Berlin", system_loss=0.0,
        strings=[{"name": None, "peak_power_kw": 1.0, "tilt": 30.0, "azimuth": 0.0}],
    )
    values, daily = forecast.fetch_forecast(config)
    return values, daily, session.get.call_args[0][0]


def test_fetch_forecast_keys_mark_interval_start(monkeypatch):
    """Der Wert für 12:00 (Mittel 11-12 Uhr) gehört zum Schlüssel 11:00."""
    eleven = int(datetime(2026, 12, 10, 11, 0, tzinfo=ZoneInfo("Europe/Berlin")).timestamp())
    values, daily, url = _fetch(monkeypatch, [eleven, eleven + 3600], [0.0, 500.0])

    assert "timeformat=unixtime" in url
    assert values == {str(eleven - 3600): 0.0, str(eleven): 500.0}


def test_unix_time_across_dst_change(monkeypatch):
    """Zeitumstellung am 25.10.2026: jeder Wert genau eine Stunde vor seinem Zeitstempel, ohne Lücke."""
    start = int(datetime(2026, 10, 24, 22, 0, tzinfo=ZoneInfo("Europe/Berlin")).timestamp())
    times = [start + i * 3600 for i in range(10)]
    values, _, _ = _fetch(monkeypatch, times, [float(i) for i in range(10)])
    assert values == {str(t - 3600): float(i) for i, t in enumerate(times)}
