from unittest.mock import Mock

import pytest

from modules.electricity_pricing.flexible_tariffs.smard import tariff
from modules.electricity_pricing.flexible_tariffs.smard.config import SmardTariffConfiguration
from modules.electricity_pricing.flexible_tariffs.smard.tariff import get_chunk_starts, parse_response

# Viertelstunden in Millisekunden, Preise in €/MWh
SERIES = [[1717200000000, 100.0], [1717200900000, 200.0], [1717201800000, None]]


def test_parse_response_net_prices():
    prices = parse_response(SmardTariffConfiguration(net=True), SERIES, 0)

    assert prices == {"1717200000": 0.0001, "1717200900": 0.0002}


def test_parse_response_gross_prices_with_tax():
    prices = parse_response(SmardTariffConfiguration(net=False, tax=19), SERIES, 0)

    assert prices == pytest.approx({"1717200000": 0.000119, "1717200900": 0.000238})


def test_parse_response_price_cap_and_surcharge():
    config = SmardTariffConfiguration(net=True, price_cap=0.00015, surcharge=0.00001)

    prices = parse_response(config, SERIES, 0)

    assert prices == pytest.approx({"1717200000": 0.00011, "1717200900": 0.00016})


def test_parse_response_skips_slots_before_start_and_without_price():
    prices = parse_response(SmardTariffConfiguration(), SERIES, 1717200900)

    assert prices == {"1717200900": 0.0002}


@pytest.mark.parametrize("start, expected", [
    pytest.param(150, [100, 200], id="current week and the following one"),
    pytest.param(250, [200], id="newest week only"),
    pytest.param(50, [100, 200], id="before the first week"),
])
def test_get_chunk_starts(start, expected):
    index = {"timestamps": [200000, 100000]}

    assert get_chunk_starts(index, start) == [chunk * 1000 for chunk in expected]


def test_fetch_prices_reads_the_chunks_in_order(monkeypatch):
    responses = {
        tariff.INDEX_URL: {"timestamps": [1717200000000, 1717804800000]},
        tariff.CHUNK_URL.format(1717200000000): {"series": [[1717113600000, 50.0], [1717200000000, 100.0]]},
        tariff.CHUNK_URL.format(1717804800000): {"series": [[1717804800000, 300.0]]},
    }
    session = Mock()
    session.get.side_effect = lambda url, timeout: Mock(json=lambda: responses[url])
    monkeypatch.setattr(tariff.req, "get_http_session", lambda: session)
    monkeypatch.setattr(tariff.timecheck, "create_unix_timestamp_current_full_hour", lambda: 1717200000)

    prices = tariff.fetch_prices(SmardTariffConfiguration())

    assert prices == {"1717200000": 0.0001, "1717804800": 0.0003}
    assert "1717113600" not in prices
