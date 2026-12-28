from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from control import data
from modules.common.component_type import ComponentType
from modules.common.simcount import _simcount
from modules.common.simcount.simcounter_state import SimCounterState


@pytest.mark.parametrize("now", [100, 90])
@pytest.mark.parametrize("power", [900, -900])
def test_non_increasing_time_keeps_both_totals_and_starts_a_new_interval(monkeypatch, mock_pub, now, power):
    general = SimpleNamespace(data=SimpleNamespace(control_interval=10))
    monkeypatch.setattr(data, "data", SimpleNamespace(general_data=general), raising=False)
    clock = Mock()
    clock.time.side_effect = [now, now + 10]
    monkeypatch.setattr(_simcount, "time", clock)
    topic = "openWB/set/system/device/4/component/7/"
    previous = SimCounterState(100, -power, 1234, 1000)

    current = _simcount.sim_count(power, topic, previous, ComponentType.BAT)

    assert (current.timestamp, current.power, current.imported, current.exported) == (now, power, 1234, 1000)
    mock_pub.pub.assert_called_once_with(topic + "simulation", vars(current))
    following = _simcount.sim_count(power, topic, current, ComponentType.BAT)
    assert (following.imported, following.exported) == ((1236.5, 1000) if power > 0 else (1234, 1002.5))
