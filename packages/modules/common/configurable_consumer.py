from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING, Callable, Optional, TypeVar, Generic

from helpermodules import timecheck
from helpermodules.pub import Pub
from modules.common.abstract_consumer import CurrentValues
from modules.common.component_context import SingleComponentUpdateContext
from modules.common.component_state import ConsumerState
from modules.common.component_type import ComponentType
from modules.common.fault_state import ComponentInfo, FaultState
from modules.common.simcount._simcounter import SimCounterConsumer
from modules.common.store._factory import get_component_value_store
from modules.common.utils.peak_filter import PeakFilter

if TYPE_CHECKING:
    from control.io_device import IoOutputRequests

T_CONSUMER = TypeVar("T_CONSUMER")


@dataclass
class SetLimitData:
    max_power: float = 0.0
    io_output_requests: Optional["IoOutputRequests"] = None


log = logging.getLogger(__name__)


class ConfigurableConsumer(Generic[T_CONSUMER]):
    def __init__(self,
                 consumer_config: T_CONSUMER,
                 initializer: Optional[Callable] = lambda: None,
                 error_handler: Optional[Callable] = lambda: None,
                 update: Optional[Callable[[], ConsumerState]] = None,
                 send_values: Optional[Callable[[CurrentValues], None]] = lambda _values: None,
                 set_power_limit: Optional[Callable] = lambda: None,
                 switch_on: Optional[Callable] = lambda: None,
                 switch_off: Optional[Callable] = lambda: None,
                 clear_rfid: Optional[Callable] = lambda: None,
                 sets_io_outputs: bool = False) -> None:
        self.config = consumer_config
        self.module_initializer = initializer
        self.module_error_handler = error_handler
        self.module_updater = update
        self.module_send_values = send_values
        self.module_set_power_limit = set_power_limit
        self.module_switch_on = switch_on
        self.module_switch_off = switch_off
        self.module_clear_rfid = clear_rfid
        # Das Modul trägt nur Werte für Ausgänge von I/O-Geräten ein und muss vor deren Schreibzugriff laufen.
        self.sets_io_outputs = sets_io_outputs

        self.error_timestamp = None
        self.sim_counter = SimCounterConsumer(self.config.id, ComponentType.CONSUMER)
        self.store = get_component_value_store(ComponentType.CONSUMER.value, self.config.id)
        self.fault_state = FaultState(ComponentInfo(self.config.id, self.config.name, ComponentType.CONSUMER.value))
        self.fault_state.on_sustained_error = self._zero_power_on_sustained_error
        self.peak_filter = PeakFilter(ComponentType.CONSUMER, self.config.id, self.fault_state)
        try:
            self.module_initializer()
        except Exception:
            log.exception(f"Initialisierung von Gerät {self.config.name} fehlgeschlagen")

    def error_handler(self) -> None:
        error_timestamp_topic = f"openWB/set/consumer/{self.config.id}/get/error_timestamp"
        if self.error_timestamp is None:
            self.error_timestamp = timecheck.create_timestamp()
            Pub().pub(error_timestamp_topic, self.error_timestamp)
            log.debug(f"Fehler bei Gerät {self.config.name} aufgetreten, "
                      f"Fehlerzeitstempel: {self.error_timestamp}")
        if timecheck.check_timestamp(self.error_timestamp, 60) is False:
            try:
                self.module_error_handler()
            except Exception:
                log.exception(f"Fehlerbehandlung für Gerät {self.config.name} fehlgeschlagen")
            else:
                log.debug(f"Fehlerbehandlung für Gerät {self.config.name} wurde durchgeführt.")

            self.error_timestamp = None
            Pub().pub(error_timestamp_topic, self.error_timestamp)

    def _zero_power_on_sustained_error(self) -> None:
        try:
            self.store.zero_power_on_sustained_error()
            self.store.update()
        except AttributeError:
            pass

    def update(self):
        try:
            with SingleComponentUpdateContext(self.fault_state, reraise=True):
                if self.module_updater is not None:
                    consumer_state = self.module_updater()
                    if consumer_state.power is None:
                        consumer_state.power = 0
                        if consumer_state.imported is None:
                            consumer_state.imported = 0
                        if consumer_state.exported is None:
                            consumer_state.exported = 0
                    else:
                        imported, exported = self.peak_filter.check_values(
                            consumer_state.power,
                            consumer_state.imported,
                            consumer_state.exported)
                        if consumer_state.imported is None or consumer_state.exported is None:
                            simulated_imported, simulated_exported = self.sim_counter.sim_count(consumer_state.power)
                            if consumer_state.imported is None:
                                imported = simulated_imported
                            if consumer_state.exported is None:
                                exported = simulated_exported
                        consumer_state.imported = imported
                        consumer_state.exported = exported
                    self.store.set(consumer_state)
        except Exception:
            self.error_handler()

    def set_power_limit(self, power_limit: float, data: SetLimitData) -> None:
        with SingleComponentUpdateContext(self.fault_state, update_always=False):
            self.module_set_power_limit(power_limit, data)

    def switch_on(self, io_output_requests: Optional["IoOutputRequests"] = None) -> None:
        with SingleComponentUpdateContext(self.fault_state, update_always=False):
            if self.sets_io_outputs:
                self.module_switch_on(io_output_requests)
            else:
                self.module_switch_on()

    def switch_off(self, io_output_requests: Optional["IoOutputRequests"] = None) -> None:
        with SingleComponentUpdateContext(self.fault_state, update_always=False):
            if self.sets_io_outputs:
                self.module_switch_off(io_output_requests)
            else:
                self.module_switch_off()

    def send_values(self, values: CurrentValues) -> None:
        with SingleComponentUpdateContext(self.fault_state, update_always=False):
            self.module_send_values(values)

    def clear_rfid(self) -> None:
        with SingleComponentUpdateContext(self.fault_state, update_always=False):
            self.module_clear_rfid()
