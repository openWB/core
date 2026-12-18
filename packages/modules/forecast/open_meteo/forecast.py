import logging
from datetime import datetime
from typing import Dict, Tuple
from zoneinfo import ZoneInfo

from modules.common import req
from modules.common.abstract_device import DeviceDescriptor
from modules.common.component_state import ForecastState

from modules.forecast.open_meteo.config import OpenMeteoForecast, OpenMeteoForecastConfiguration

# > 48h, damit "morgen" nach Mitternacht schon vor dem ersten Abruf des neuen Tages vollständig vorliegt
OPEN_METEO_FORECAST_HOURS = 60
# Länge eines Open-Meteo-Werts (hourly)
OPEN_METEO_INTERVAL_SECONDS = 3600
log = logging.getLogger("forecast")


def is_configuration_complete(config: OpenMeteoForecastConfiguration) -> bool:
    """Prüfe, ob die Open-Meteo-Konfiguration alle erforderlichen Felder hat."""
    return len(config.strings) > 0


def _require(value, field_name: str):
    if (
        value is None
        or (isinstance(value, str) and len(value.strip()) == 0)
        or (isinstance(value, list) and len(value) == 0)
    ):
        raise ValueError(f"Missing required forecast config field: {field_name}")
    return value


def fetch_forecast(config: OpenMeteoForecastConfiguration) -> Tuple[Dict[str, float], Dict[str, float]]:
    latitude = _require(config.latitude, "latitude")
    longitude = _require(config.longitude, "longitude")
    timezone = _require(config.timezone, "timezone")
    system_loss = float(config.system_loss if config.system_loss is not None else 0.14)

    string_configs_raw = _require(config.strings, "strings")
    if len(string_configs_raw) == 0:
        raise ValueError("Es wurden noch keine Strings konfiguriert!")
    if len(string_configs_raw) > 6:
        log.warning("Es wurden mehr als 6 Strings konfiguriert. Es werden nur die ersten 6 verwendet.")
    string_configs = string_configs_raw[:6]

    log.info(f"Open-Meteo-Abruf gestartet (Strings={len(string_configs)}, Zeitzone={timezone})")

    values: Dict[str, float] = {}
    for string_config in string_configs:
        string_peak_power_kw = float(_require(string_config.get("peak_power_kw"), "strings[].peak_power_kw"))
        if string_peak_power_kw <= 0:
            raise ValueError("Missing required forecast config field: strings[].peak_power_kw")

        string_tilt = float(_require(string_config.get("tilt"), "strings[].tilt"))
        string_azimuth = float(_require(string_config.get("azimuth"), "strings[].azimuth"))

        url = (
            "https://api.open-meteo.com/v1/forecast"
            f"?latitude={latitude}"
            f"&longitude={longitude}"
            "&hourly=global_tilted_irradiance"
            f"&timezone={timezone}"
            # Unix-Zeit, da Ortszeiten eine Zeitumstellung im Abrufzeitraum nicht berücksichtigen
            "&timeformat=unixtime"
            f"&tilt={string_tilt}"
            f"&azimuth={string_azimuth}"
        )

        response = req.get_http_session().get(url, timeout=(2, 6)).json()
        log.debug(f"Open-Meteo-Antwort erhalten: {response}")
        hourly = response.get("hourly", {})
        times = hourly.get("time", [])
        radiation = hourly.get("global_tilted_irradiance", [])
        for timestamp, value in zip(times[:OPEN_METEO_FORECAST_HOURS], radiation[:OPEN_METEO_FORECAST_HOURS]):
            if value is None:
                continue
            # STC: Nennleistung ist bei 1000 W/m² definiert; skaliere linear mit Einstrahlung und wende Verluste an
            estimated_power_w = max(
                0.0,
                string_peak_power_kw * 1000.0 * (float(value) / 1000.0) * (1.0 - system_loss)
            )
            # Open-Meteo stempelt das Mittel der Vorstunde mit dem Intervallende, openWB erwartet den Beginn
            timestamp_key = str(__parse_timestamp(timestamp, timezone) - OPEN_METEO_INTERVAL_SECONDS)
            values[timestamp_key] = values.get(timestamp_key, 0.0) + estimated_power_w

    daily_kwh = _calculate_daily_kwh(values)
    log.info(f"Open-Meteo-Abruf beendet (Werte={len(values)}, Tage={len(daily_kwh)})")
    return values, daily_kwh


def _calculate_daily_kwh(values: Dict[str, float]) -> Dict[str, float]:
    """Berechne tägliche Energiewerte aus stündlichen Leistungswerten."""
    points: list[tuple[datetime, float]] = []
    for timestamp, value in values.items():
        try:
            if timestamp.isdigit():
                parsed_ts = datetime.fromtimestamp(int(timestamp))
            else:
                parsed_ts = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
            points.append((parsed_ts, float(value)))
        except (TypeError, ValueError):
            continue

    if not points:
        return {}

    points.sort(key=lambda item: item[0])
    deltas = [
        int((points[index + 1][0] - points[index][0]).total_seconds())
        for index in range(len(points) - 1)
        if 0 < int((points[index + 1][0] - points[index][0]).total_seconds()) <= 21600
    ]
    fallback_step_seconds = min(deltas) if deltas else 3600

    daily_wh: Dict[str, float] = {}
    for index, (timestamp, power_w) in enumerate(points):
        if index + 1 < len(points):
            step_seconds = int((points[index + 1][0] - timestamp).total_seconds())
            if step_seconds <= 0 or step_seconds > 21600:
                step_seconds = fallback_step_seconds
        else:
            step_seconds = fallback_step_seconds
        date_key = timestamp.date().isoformat()
        daily_wh[date_key] = daily_wh.get(date_key, 0.0) + max(0.0, power_w) * (step_seconds / 3600.0)

    return {date_key: energy_wh / 1000.0 for date_key, energy_wh in daily_wh.items()}


def __parse_timestamp(value, timezone_name: str) -> int:
    if isinstance(value, (int, float)) or (isinstance(value, str) and value.isdigit()):
        return int(value)
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZoneInfo(timezone_name))
    return int(parsed.timestamp())


def create_forecast(config: OpenMeteoForecast):
    def updater():
        values, daily_kwh = fetch_forecast(config.configuration)
        return ForecastState(forecast_values=values, daily_kwh=daily_kwh)
    return updater


device_descriptor = DeviceDescriptor(configuration_factory=OpenMeteoForecast)
