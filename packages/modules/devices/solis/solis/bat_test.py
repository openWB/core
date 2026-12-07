from unittest.mock import Mock

import pytest

from modules.devices.solis.solis import bat
from modules.devices.solis.solis.bat import SolisBat
from modules.devices.solis.solis.config import SolisBatSetup
from modules.devices.solis.solis.version import SolisVersion


@pytest.mark.parametrize("raw_power, direction, expected_power, expected_current", [
    pytest.param(4300, 1, -4300, -2.2, id="discharging_magnitude_only"),
    pytest.param(-4300, 1, -4300, -2.2, id="discharging_signed_register"),
    pytest.param(4300, 0, 4300, 2.2, id="charging_magnitude_only"),
    pytest.param(0, 0, 0, 2.2, id="idle"),
])
def test_bat_power_sign_comes_from_direction_register(monkeypatch, raw_power, direction, expected_power,
                                                      expected_current):
    registers = {33149: raw_power, 33139: 26, 33134: 22, 33135: direction}
    client = Mock()
    client.read_input_registers.side_effect = lambda address, *args, **kwargs: registers[address]
    store = Mock()
    monkeypatch.setattr(bat, "get_component_value_store", Mock(return_value=store))
    monkeypatch.setattr(bat, "SimCounter", Mock(return_value=Mock(sim_count=Mock(return_value=(1.0, 2.0)))))
    monkeypatch.setattr(bat, "PeakFilter", Mock())
    component = SolisBat(SolisBatSetup(), device_id=1, client=client, version=SolisVersion.hybrid_s)
    component.initialize()

    component.update()

    state = store.set.call_args[0][0]
    assert state.power == expected_power
    assert state.currents == pytest.approx([expected_current / 3] * 3)
