from threading import Thread
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from control import data
from control.consumer.usage import ConsumerUsage
from control.io_device import IoOutputRequests
from control.process import Process, StepwiseControlEebus, StepwiseControlIo
from modules.common.abstract_io import AbstractIoDevice
from modules.common.configurable_consumer import SetLimitData
from modules.common.configurable_io import ConfigurableIo
from modules.common.fault_state import ComponentInfo, FaultState
from modules.common.fault_state_level import FaultStateLevel
from modules.io_actions.controllable_consumers.dimming_direct_control.api import DimmingDirectControl
from modules.io_devices.dimm_kit.config import IoLan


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


def create_consumer(sets_io_outputs: bool, usage: ConsumerUsage = ConsumerUsage.SUSPENDABLE_TUNABLE) -> Mock:
    consumer = Mock()
    consumer.num = 3
    consumer.data.usage.type = usage
    consumer.data.set.current = 6
    consumer.data.config.max_power = 3000
    consumer.data.set.power = 1500
    consumer.module.sets_io_outputs = sets_io_outputs
    return consumer


def test_tunable_consumer_setting_io_outputs_is_called_synchronously():
    consumer = create_consumer(sets_io_outputs=True)
    requests = IoOutputRequests()

    thread = Process()._start_consumer(consumer, requests)

    assert thread is None
    consumer.module.set_power_limit.assert_called_once_with(
        1500, SetLimitData(max_power=3000, io_output_requests=requests))


def test_tunable_consumer_is_started_as_thread():
    consumer = create_consumer(sets_io_outputs=False)
    requests = IoOutputRequests()

    thread = Process()._start_consumer(consumer, requests)

    assert isinstance(thread, Thread)
    consumer.module.set_power_limit.assert_not_called()
    assert thread._target is consumer.module.set_power_limit
    assert thread._args == (1500, SetLimitData(max_power=3000, io_output_requests=requests))


@pytest.mark.parametrize("usage", [ConsumerUsage.METER_ONLY])
def test_meter_only_consumer_is_not_started(usage):
    consumer = create_consumer(sets_io_outputs=True)
    consumer.data.usage.type = usage

    assert Process()._start_consumer(consumer, IoOutputRequests()) is None
    consumer.module.set_power_limit.assert_not_called()


@pytest.mark.parametrize("usage", [ConsumerUsage.SUSPENDABLE_ONOFF, ConsumerUsage.CONTINUOUS])
@pytest.mark.parametrize("current, switch_on", [(6, True), (0, False)])
def test_switchable_consumer_setting_io_outputs_is_called_synchronously(usage, current, switch_on):
    consumer = create_consumer(sets_io_outputs=True, usage=usage)
    consumer.data.set.current = current
    requests = IoOutputRequests()

    thread = Process()._start_consumer(consumer, requests)

    assert thread is None
    called, not_called = ((consumer.module.switch_on, consumer.module.switch_off) if switch_on
                          else (consumer.module.switch_off, consumer.module.switch_on))
    called.assert_called_once_with(requests)
    not_called.assert_not_called()


@pytest.mark.parametrize("usage", [ConsumerUsage.SUSPENDABLE_ONOFF, ConsumerUsage.CONTINUOUS])
@pytest.mark.parametrize("current, switch_on", [(6, True), (0, False)])
def test_switchable_consumer_is_started_as_thread(usage, current, switch_on):
    consumer = create_consumer(sets_io_outputs=False, usage=usage)
    consumer.data.set.current = current

    thread = Process()._start_consumer(consumer, IoOutputRequests())

    assert isinstance(thread, Thread)
    assert thread._target is (consumer.module.switch_on if switch_on else consumer.module.switch_off)
    assert thread._args == ()
    consumer.module.switch_on.assert_not_called()
    consumer.module.switch_off.assert_not_called()


def test_failing_io_action_does_not_prevent_outputs_of_consumers_from_being_written(monkeypatch):
    writer = Mock(return_value=None)
    consumer_io = ConfigurableIo(config=IoLan(id=1), component_reader=Mock(), component_writer=writer)
    action_io = ConfigurableIo(config=IoLan(id=2), component_reader=Mock(), component_writer=Mock())
    consumer = create_consumer(sets_io_outputs=True)
    consumer.module.set_power_limit.side_effect = (
        lambda power, set_limit_data: set_limit_data.io_output_requests.set_analog(1, "AO1", 50))
    # Aktion mit einem Ausgang, den es nicht gibt
    action = Mock(spec=DimmingDirectControl)
    action.config = Mock()
    action.config.name = "Direktsteuerung"
    action.config.configuration.devices = [{"type": "io", "id": 99, "digital_output": "DO1"}]
    action.dimming_via_direct_control.return_value = (None, None)
    monkeypatch.setattr(data, "data", SimpleNamespace(
        cp_data={},
        bat_all_data=SimpleNamespace(data=SimpleNamespace(set=SimpleNamespace(set_limit=False))),
        consumer_data={"consumer3": consumer},
        io_actions=SimpleNamespace(iter_actions_with_io_device=lambda: [(action, action_io)]),
        system_data={"io1": consumer_io, "io2": action_io},
        io_states={"io_states1": object(), "io_states2": object()}), raising=False)
    monkeypatch.setattr(Process, "_update_state_consumer", lambda self, consumer: None)

    Process().process_algorithm_results()

    writer.assert_called_once_with({"AO1": 50}, None)
    assert action_io.fault_state.fault_state == FaultStateLevel.ERROR
