from unittest.mock import Mock

import pytest

from modules.common.component_state import TariffState
from modules.electricity_pricing.grid_fees.fixed_hours import tariff
from modules.electricity_pricing.grid_fees.fixed_hours.config import (FixedHoursGridFee,
                                                                      FixedHoursGridFeeConfiguration)


@pytest.mark.parametrize("net, expected", [
    pytest.param(True, {"1": 0.0001}, id="netto"),
    pytest.param(False, {"1": 0.0001 * 1.19}, id="brutto_mit_mehrwertsteuer"),
])
def test_grid_fee_prices_net_or_gross(monkeypatch, net, expected):
    monkeypatch.setattr(tariff, "create_electricity_tariff_dynamic",
                        Mock(return_value=lambda: TariffState(prices={"1": 0.0001})))
    config = FixedHoursGridFee(configuration=FixedHoursGridFeeConfiguration(net=net, tax=19))

    assert tariff.create_electricity_tariff(config)().prices == pytest.approx(expected)
