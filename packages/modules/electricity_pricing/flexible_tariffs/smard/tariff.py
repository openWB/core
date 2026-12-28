import logging
from typing import Dict, List, Tuple
from helpermodules import timecheck
from modules.common import req
from modules.common.abstract_device import DeviceDescriptor
from modules.common.component_state import TariffState
from modules.electricity_pricing.flexible_tariffs.smard.config import SmardTariff, SmardTariffConfiguration

log = logging.getLogger("tariff")

# Day-Ahead-Großhandelspreise Deutschland/Luxemburg in Viertelstunden (€/MWh), von der Bundesnetzagentur
# bereitgestellt (https://www.smard.de, CC BY 4.0). Die Daten liegen in Wochendateien, der Index nennt deren Beginn.
BASE_URL = "https://www.smard.de/app/chart_data/4169/DE"
INDEX_URL = f"{BASE_URL}/index_quarterhour.json"
CHUNK_URL = BASE_URL + "/4169_DE_quarterhour_{}.json"


def parse_response(config: SmardTariffConfiguration, series: List[List], start: int) -> Dict[str, float]:
    """Preise ab start (Unix-Sekunden). Viertelstunden ohne Preis sind noch nicht veröffentlicht."""
    prices: Dict[str, float] = {}
    for timestamp_ms, price_per_MWh in series:
        timestamp = int(timestamp_ms) // 1000
        if price_per_MWh is None or timestamp < start:
            continue
        formatted_price = float(price_per_MWh) / 1000000
        if config.price_cap is not None:
            formatted_price = min(formatted_price, config.price_cap)
        formatted_price += config.surcharge
        if config.net is False:
            formatted_price = formatted_price * (1 + config.tax / 100)
        prices[str(timestamp)] = formatted_price
    log.debug("converted prices: %s : %s", len(prices), prices)
    return prices


def get_chunk_starts(index: Dict, start: int) -> List[int]:
    """Beginn der Wochendatei, die start enthält, und der folgenden: neue Preise können schon in der nächsten Woche
    liegen. Die Liste ist aufsteigend sortiert."""
    chunk_starts = sorted(int(timestamp) for timestamp in index["timestamps"])
    current = [chunk_start for chunk_start in chunk_starts if chunk_start // 1000 <= start]
    first = current[-1] if current else chunk_starts[0]
    return [chunk_start for chunk_start in chunk_starts if chunk_start >= first]


def fetch_prices(config: SmardTariffConfiguration) -> Dict[str, float]:
    session = req.get_http_session()
    start = timecheck.create_unix_timestamp_current_full_hour()
    log.debug("fetching tariffs: %s", INDEX_URL)
    index = session.get(INDEX_URL, timeout=(10, 20)).json()
    series: List[Tuple] = []
    for chunk_start in get_chunk_starts(index, start):
        series.extend(session.get(CHUNK_URL.format(chunk_start), timeout=(10, 20)).json()["series"])
    return parse_response(config, series, start)


def create_electricity_tariff(config: SmardTariff):
    def updater():
        return TariffState(prices=fetch_prices(config.configuration))
    return updater


device_descriptor = DeviceDescriptor(configuration_factory=SmardTariff)
