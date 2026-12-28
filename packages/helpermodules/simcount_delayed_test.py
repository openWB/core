import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from control import data
from helpermodules.subdata import SubData
from modules.common.component_type import ComponentType
from modules.common.simcount import SimCounter, SimCounterState, _simcount


def _deliver(counter, payload, retained=True):
    devices = {"device4": SimpleNamespace(components={"component7": SimpleNamespace(sim_counter=counter)})}
    message = SimpleNamespace(topic="openWB/system/device/4/component/7/simulation",
                              payload=json.dumps(payload).encode(), retain=retained)
    SubData.process_system_topic(Mock(), Mock(), devices, message)


@pytest.mark.parametrize("power", [900, -900])
def test_delayed_retained_state(monkeypatch, mock_pub, power):
    clock = Mock()
    clock.time.side_effect = [100, 110, 120, 130]
    monkeypatch.setattr(_simcount, "time", clock)
    general = SimpleNamespace(data=SimpleNamespace(control_interval=10))
    battery = SimpleNamespace(data=SimpleNamespace(get=SimpleNamespace(imported=1000, exported=2000)))
    monkeypatch.setattr(data, "data", SimpleNamespace(general_data=general, bat_data={"bat7": battery}), raising=False)
    counter = SimCounter(4, 7, ComponentType.BAT)
    counter.sim_count(power)
    snapshot = mock_pub.pub.call_args.args[1]
    counter.sim_count(power)
    counter.sim_count(power)

    # Deliver the earlier snapshot after two local intervals, then continue counting.
    before = counter.data
    _deliver(counter, snapshot)
    assert counter.data is before
    following = counter.sim_count(power)
    assert following == ((1007.5, 2000) if power > 0 else (1000, 2007.5))


@pytest.mark.parametrize("retained, imported, exported, accepted", [
    (True, 995, 2000, False),
    (True, 1000, 2000, False),
    (True, 1002, 2000, True),
    (False, 995, 2000, True),
])
def test_restore_uses_energy_not_wall_clock(retained, imported, exported, accepted):
    counter = SimCounter(4, 7, ComponentType.BAT)
    current = SimCounterState(100, 900, 1000, 2000)
    counter.data = current
    snapshot = SimCounterState(110 if imported < 1000 else 90, 0, imported, exported)
    _deliver(counter, vars(snapshot), retained)
    assert vars(counter.data) == vars(snapshot if accepted else current)
