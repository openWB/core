import pytest

from dataclass_utils import asdict, dataclass_from_dict
from modules.devices.fronius.fronius_http_api.config import FroniusInverterConfiguration
from modules.devices.fronius.fronius_sunspec.config import FroniusSunspecInverterConfiguration
from modules.devices.fronius.fronius_sunspec.inv_version import FroniusInverterVersion
from modules.devices.e3dc.e3dc.config import E3dcInverterConfiguration
from modules.devices.rct.rct.config import RctInverterConfiguration


@pytest.mark.parametrize("config_type, saved, expected", [
    (RctInverterConfiguration, {}, True),
    (E3dcInverterConfiguration, {}, True),
    (FroniusInverterConfiguration, {}, True),
    (FroniusInverterConfiguration, {"secondary_id": 1}, False),
    (FroniusSunspecInverterConfiguration, {}, True),
    (FroniusSunspecInverterConfiguration, {"version": FroniusInverterVersion.ac.value}, False),
])
def test_pv_power_flag_depends_on_actual_measurement(config_type, saved, expected):
    config = dataclass_from_dict(config_type, saved)
    assert config.inverter_reports_pv_power is expected
    assert dataclass_from_dict(config_type, asdict(config)).inverter_reports_pv_power is expected
