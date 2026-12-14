from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from control import data
from control.process import Process, StepwiseControlEebus, StepwiseControlIo
from modules.common.abstract_io import AbstractIoDevice
from modules.common.fault_state import ComponentInfo, FaultState
from modules.common.fault_state_level import FaultStateLevel


@pytest.mark.parametrize("action_type", [StepwiseControlEebus, StepwiseControlIo])
@pytest.mark.parametrize("outputs", [None, {"DO1": False, "DO2": False}])
def test_stepwise_output_unavailable_or_writable(monkeypatch, action_type, outputs):
    action = action_type.__new__(action_type)
    action.config = SimpleNamespace(name="Stufensteuerung", configuration=SimpleNamespace(
        passthrough_enabled=True, io_output_device=1,
        output_pattern=[{"value": 0.6, "matrix": {"DO1": True, "DO2": False}}]))
    action.control_stepwise = Mock(return_value=(0.6, None))
    fault = FaultState(ComponentInfo(0, "Steuerbox", "io"))
    fault.store_error = Mock()
    io_states = {"io_states1": SimpleNamespace(data=SimpleNamespace(
        set=SimpleNamespace(digital_output=outputs)))}
    io = Mock(spec=AbstractIoDevice)
    io.config = SimpleNamespace(id=1)
    state = SimpleNamespace(cp_data={}, consumer_data={}, system_data={"io1": io}, io_states=io_states,
                            bat_all_data=SimpleNamespace(data=SimpleNamespace(set=SimpleNamespace(set_limit=False))),
                            io_actions=SimpleNamespace(iter_actions_with_io_device=lambda: [(
                                action, SimpleNamespace(fault_state=fault))]))
    monkeypatch.setattr(data, "data", state, raising=False)

    Process().process_algorithm_results()

    if outputs is None:
        assert fault.fault_state == FaultStateLevel.ERROR
        assert fault.fault_str == "Ausgänge des I/O-Geräts 1 sind nicht verfügbar. " \
                                  "Bitte Verbindung und Konfiguration prüfen."
        io.write.assert_called_once_with(None, None)
    else:
        io.write.assert_called_once_with(None, {"DO1": True, "DO2": False})
        assert fault.fault_state == FaultStateLevel.NO_ERROR
