from dataclasses import dataclass, field
import logging
from typing import Dict, Iterator, Optional, Tuple, Union
from control import data
from control.limiting_value import LoadmanagementLimit
from helpermodules.constants import NO_ERROR
from modules.common.configurable_io import ConfigurableIo
from modules.common.fault_state import FaultStateContext
from modules.io_actions.controllable_consumers.dimming.api_eebus import DimmingEebus
from modules.io_actions.controllable_consumers.dimming.api_io import DimmingIo

from modules.io_actions.controllable_consumers.load_manager.api import LoadManager

from modules.io_actions.controllable_consumers.dimming_direct_control.api import DimmingDirectControl
from modules.io_actions.controllable_consumers.ripple_control_receiver.api import RippleControlReceiver
from modules.io_actions.generator_systems.stepwise_control.api_eebus import StepwiseControlEebus
from modules.io_actions.generator_systems.stepwise_control.api_io import StepwiseControlIo

log = logging.getLogger(__name__)

IoAction = Union[
    DimmingIo,
    DimmingEebus,
    DimmingDirectControl,
    RippleControlReceiver,
    StepwiseControlEebus,
    StepwiseControlIo,
    LoadManager,
]


@dataclass
class Get:
    analog_input: Dict[int, float] = None
    analog_output: Dict[int, float] = None
    digital_input: Dict[int, bool] = None
    digital_output: Dict[int, bool] = None
    analog_input_prev: Dict[int, float] = None
    analog_output_prev: Dict[int, float] = None
    digital_input_prev: Dict[int, bool] = None
    digital_output_prev: Dict[int, bool] = None
    fault_str: str = NO_ERROR
    fault_state: int = 0


def get_factory():
    return Get()


@dataclass
class Set:
    analog_output: Dict[int, float] = None
    analog_output_prev: Dict[int, float] = None
    digital_output: Dict[int, bool] = None
    digital_output_prev: Dict[int, bool] = None


def set_factory():
    return Set()


@dataclass
class IoDeviceData:
    get: Get = field(default_factory=get_factory)
    set: Set = field(default_factory=set_factory)


class IoStates:
    def __init__(self, num: Union[int, str]):
        self.num = num
        self.data = IoDeviceData()


class IoOutputRequests:
    """Sammelt in einem Regelzyklus die Ausgänge der I/O-Geräte, die gesetzt werden sollen. Es werden nur die
    angeforderten Ausgänge gehalten, alle anderen bleiben unverändert."""

    def __init__(self) -> None:
        self._analog: Dict[int, Dict[str, float]] = {}
        self._digital: Dict[int, Dict[str, bool]] = {}

    @staticmethod
    def _check_io_device(io_id: int) -> None:
        if f"io_states{io_id}" not in data.data.io_states:
            raise KeyError(f"I/O device io{io_id} not found.")

    def set_analog(self, io_id: int, output: str, value: float) -> None:
        self._check_io_device(io_id)
        self._analog.setdefault(io_id, {})[output] = value

    def set_digital(self, io_id: int, output: str, value: bool) -> None:
        self._check_io_device(io_id)
        self._digital.setdefault(io_id, {})[output] = value

    def get(self, io_id: int) -> Tuple[Optional[Dict[str, float]], Optional[Dict[str, bool]]]:
        return self._analog.get(io_id), self._digital.get(io_id)


class IoActions:
    def __init__(self):
        self.actions: Dict[int, IoAction] = {}

    def iter_actions_with_io_device(self) -> Iterator[Tuple[IoAction, ConfigurableIo]]:
        for action in self.actions.values():
            io_device = data.data.system_data.get(f"io{action.config.configuration.io_device}")
            if not isinstance(io_device, ConfigurableIo):
                log.error(f"I/O device io{action.config.configuration.io_device} not found.")
                continue
            yield action, io_device

    def setup(self):
        for action, io_device in self.iter_actions_with_io_device():
            with FaultStateContext(io_device.fault_state, update_always=False):
                action.setup()

    def dimming_get_import_power_left(self,
                                      device: Dict[str, Union[int, str]]
                                      ) -> Tuple[Optional[float], LoadmanagementLimit]:
        for action, io_device in self.iter_actions_with_io_device():
            with FaultStateContext(io_device.fault_state, update_always=False):
                if isinstance(action, (DimmingIo, DimmingEebus)):
                    for d in action.config.configuration.devices:
                        if device == d:
                            return action.dimming_get_import_power_left()
        else:
            return None, LoadmanagementLimit(None, None)

    def dimming_set_import_power_left(self,
                                      device: Dict[str, Union[int, str]], used_power: float) -> Optional[float]:
        for action, io_device in self.iter_actions_with_io_device():
            with FaultStateContext(io_device.fault_state, update_always=False):
                if isinstance(action, (DimmingIo, DimmingEebus)):
                    for d in action.config.configuration.devices:
                        if d == device:
                            return action.dimming_set_import_power_left(used_power)

    def dimming_via_direct_control(self,
                                   device: Dict[str, Union[int, str]]) -> Tuple[Optional[float], LoadmanagementLimit]:
        for action, io_device in self.iter_actions_with_io_device():
            with FaultStateContext(io_device.fault_state, update_always=False):
                if isinstance(action, DimmingDirectControl):
                    for d in action.config.configuration.devices:
                        if device == d:
                            return action.dimming_via_direct_control()
        else:
            return None, LoadmanagementLimit(None, None)

    def ripple_control_receiver(self, device: Dict[str, Union[int, str]]) -> Tuple[float, LoadmanagementLimit]:
        for action, io_device in self.iter_actions_with_io_device():
            with FaultStateContext(io_device.fault_state, update_always=False):
                if isinstance(action, RippleControlReceiver):
                    for d in action.config.configuration.devices:
                        if device == d:
                            return action.ripple_control_receiver()
        else:
            return 1, LoadmanagementLimit(None, None)

    def stepwise_control(self, device_id: int) -> Tuple[Optional[float], LoadmanagementLimit]:
        for action, io_device in self.iter_actions_with_io_device():
            with FaultStateContext(io_device.fault_state, update_always=False):
                if isinstance(action, (StepwiseControlEebus, StepwiseControlIo)):
                    if device_id in [component["id"] for component in action.config.configuration.devices]:
                        return action.control_stepwise()
        else:
            return None, LoadmanagementLimit(None, None)

    def get_limit_loadmanager(self) -> Tuple[Optional[float], Optional[float], LoadmanagementLimit]:
        for action in self.actions.values():
            if isinstance(action, LoadManager):
                return action.loadmanager_get_import_power_left()
        else:
            return None, None, LoadmanagementLimit(None, None)

    def set_limit_loadmanager(self, used_power: float) -> Optional[float]:
        for action in self.actions.values():
            if isinstance(action, LoadManager):
                return action.loadmanager_set_import_power_left(used_power, used_power/230)
