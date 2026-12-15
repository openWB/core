import logging
import threading
from typing import Dict, Mapping, Optional, TypeVar, Generic, Callable, Union

from helpermodules import timecheck
from helpermodules.pub import Pub
from modules.common import store
from modules.common.abstract_io import AbstractIoDevice
from modules.common.component_context import SingleComponentUpdateContext
from modules.common.component_state import IoState
from modules.common.component_type import ComponentType
from modules.common.fault_state import ComponentInfo, FaultState


T_IO_CONFIG = TypeVar("T_IO_CONFIG")
T_OUTPUT = TypeVar("T_OUTPUT", bool, float)
log = logging.getLogger(__name__)


class ConfigurableIo(Generic[T_IO_CONFIG], AbstractIoDevice):
    def __init__(self,
                 config: T_IO_CONFIG,
                 component_reader: Callable[[], IoState],
                 component_writer: Callable[[Optional[Dict[str, float]], Optional[Dict[str, bool]]], Optional[IoState]],
                 initializer: Callable = lambda: None,
                 error_handler: Callable = lambda: None,
                 shutdown_handler: Callable = lambda: None) -> None:
        self.config = config
        self.__error_handler = error_handler
        self.__shutdown_handler = shutdown_handler
        self.fault_state = FaultState(ComponentInfo(self.config.id, self.config.name,
                                      ComponentType.IO.value))
        self.store = store.get_io_value_store(self.config.id)
        # zuletzt gelesener bzw. geschriebener Zustand der Ein- und Ausgänge
        self.io_state = IoState()
        # Lesen und Schreiben laufen in getrennten Threads. Ohne Sperre könnte ein Lesezugriff, der vor einem
        # Schreibzugriff begonnen hat, danach den älteren Zustand wieder in io_state eintragen.
        self._io_lock = threading.RLock()
        self.set_manual: Dict = {"analog_output": {}, "digital_output": {}}
        self.error_timestamp = None
        with SingleComponentUpdateContext(self.fault_state):
            self.component_reader = component_reader
            self.component_writer = component_writer
            initializer()

    def shutdown(self) -> None:
        self.__shutdown_handler()

    def error_handler(self) -> None:
        error_timestamp_topic = f"openWB/set/system/device/{self.config.id}/error_timestamp"
        if self.error_timestamp is None:
            self.error_timestamp = timecheck.create_timestamp()
            Pub().pub(error_timestamp_topic, self.error_timestamp)
            log.debug(
                f"Fehler bei Gerät {self.config.name} aufgetreten, Fehlerzeitstempel: {self.error_timestamp}")
        if timecheck.check_timestamp(self.error_timestamp, 60) is False:
            try:
                self.__error_handler()
            except Exception:
                log.exception(f"Fehlerbehandlung für Gerät {self.config.name} fehlgeschlagen")
            else:
                log.debug(f"Fehlerbehandlung für Gerät {self.config.name} wurde durchgeführt.")

            self.error_timestamp = None
            Pub().pub(error_timestamp_topic, self.error_timestamp)

    def read(self) -> None:
        if hasattr(self, "component_reader"):
            # Wenn beim Initialisieren etwas schief gelaufen ist, ursprüngliche Fehlermeldung beibehalten
            try:
                with self._io_lock, SingleComponentUpdateContext(self.fault_state, reraise=True):
                    self.io_state = self.component_reader()
                    self.store.set(self.io_state)
            except Exception:
                self.error_handler()

    def update_manual_output(self, manual: Dict[str, T_OUTPUT], output: Dict[str, T_OUTPUT], string: str,
                             topic_suffix: str) -> None:
        if len(manual) > 0:
            log.debug(f"Manuell gesetzte {string} Ausgänge: {manual}")
            for manual_out_pin, manual_out_value in manual.items():
                output[manual_out_pin] = manual_out_value
                # nur die in diesem Zyklus gesetzten manuellen Ausgänge setzen, für nächsten Zyklus zurücksetzen
                Pub().pub(f"openWB/set/io/{self.config.id}/set/manual/{topic_suffix}/{manual_out_pin}", "")

    def apply_written_outputs(self, analog_output: Dict[str, float], digital_output: Dict[str, bool]) -> None:
        """Übernimmt erfolgreich geschriebene Ausgänge in den Zwischenspeicher. Bis zum nächsten Lesen sonst würden
        weitere Teilanforderungen gegen den alten Zustand verglichen und mit ihm ergänzt."""
        state = self.io_state
        analog_output = {**(state.analog_output or {}), **analog_output} if analog_output else state.analog_output
        digital_output = {**(state.digital_output or {}), **digital_output} if digital_output else state.digital_output
        self.io_state = IoState(analog_input=state.analog_input, digital_input=state.digital_input,
                                analog_output=analog_output, digital_output=digital_output)

    @staticmethod
    def get_changed_outputs(requested: Optional[Dict[str, T_OUTPUT]],
                            current: Optional[Mapping[str, Union[bool, float]]]) -> Dict[str, T_OUTPUT]:
        """Gibt nur die angeforderten Ausgänge zurück, die vom zuletzt gelesenen Zustand abweichen."""
        current = current or {}
        return {pin: value for pin, value in (requested or {}).items()
                if pin not in current or current[pin] != value}

    def write(self, analog_output: Optional[Dict[str, float]], digital_output: Optional[Dict[str, bool]]) -> None:
        """Schreibt die angeforderten Ausgänge. Es müssen nur die Ausgänge übergeben werden, die gesetzt werden
        sollen. Nicht übergebene Ausgänge bleiben unverändert."""
        if hasattr(self, "component_writer"):
            # Wenn beim Initialisieren etwas schief gelaufen ist, ursprüngliche Fehlermeldung beibehalten
            try:
                with self._io_lock, SingleComponentUpdateContext(self.fault_state, update_always=False, reraise=True):
                    analog_output = dict(analog_output or {})
                    digital_output = dict(digital_output or {})
                    self.update_manual_output(self.set_manual["analog_output"],
                                              analog_output, "analoge", "analog_output")
                    self.update_manual_output(self.set_manual["digital_output"],
                                              digital_output, "digitale", "digital_output")
                    analog_output = self.get_changed_outputs(analog_output, self.io_state.analog_output)
                    digital_output = self.get_changed_outputs(digital_output, self.io_state.digital_output)
                    if analog_output or digital_output:
                        io_state = self.component_writer(analog_output or None, digital_output or None)
                        if io_state is not None:
                            self.io_state = io_state
                            self.store.set(io_state)
                        else:
                            self.apply_written_outputs(analog_output, digital_output)
            except Exception:
                self.error_handler()
