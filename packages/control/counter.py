"""Zähler-Logik
"""
from modules.common.utils.component_parser import get_component_name_by_id
from modules.common.fault_state import FaultStateLevel
from helpermodules.phase_handling import convert_cp_currents_to_evu_currents
from helpermodules.constants import COMPONENT_ERROR_DURATION, NO_ERROR
from helpermodules import timecheck
from dataclass_utils.factories import currents_list_factory, voltages_list_factory
from control.load_protocol import Load
from control.consumer.consumer import Consumer
from control.chargepoint.chargepoint_state import ChargepointState
from control.chargepoint.chargepoint import Chargepoint
from control.chargemode import Chargemode
from control.algorithm.filter_chargepoints import get_loads_by_chargemodes
from dataclasses import dataclass, field
from enum import Enum
import logging
import operator
from typing import List, Optional, Tuple

from control import data
from control.algorithm.chargemodes import CONSIDERED_CHARGE_MODES_BIDI_DISCHARGE

log = logging.getLogger(__name__)


def get_counter_default_config():
    return {"max_power_errorcase": 7000,
            "max_currents": [35]*3,
            "max_total_power": 24000,
            "max_import_power": 0,
            "is_home_consumption_counter": CounterMode.AUTO_HOME_CONSUMPTION.value,
            }


class ControlRangeState(Enum):
    BELOW = -1
    MIDDLE = 0
    ABOVE = 1


class CounterMode(Enum):
    NOT_HOME_CONSUMPTION = "no_home_consumption"
    HOME_CONSUMPTION = "home_consumption"
    AUTO_HOME_CONSUMPTION = "auto_home_consumption"


@dataclass
class Config:
    max_power_errorcase: float = field(default=7000, metadata={"topic": "config/max_power_errorcase"})
    max_currents: List[float] = field(default_factory=currents_list_factory, metadata={
                                      "topic": "config/max_currents"})
    max_total_power: float = field(default=0, metadata={"topic": "config/max_total_power"})
    max_import_power: int = field(default=0, metadata={"topic": "config/max_import_power"})

    is_home_consumption_counter: str = field(default=CounterMode.AUTO_HOME_CONSUMPTION.value, metadata={
        "topic": "config/is_home_consumption_counter"})


def config_factory() -> Config:
    return Config()


@dataclass
class Get:
    powers: List[float] = field(default_factory=currents_list_factory, metadata={
        "topic": "get/powers"})
    currents: List[float] = field(default_factory=currents_list_factory, metadata={
                                  "topic": "get/currents"})
    voltages: List[float] = field(default_factory=voltages_list_factory, metadata={
                                  "topic": "get/voltages"})
    power_factors: List[float] = field(default_factory=currents_list_factory, metadata={
        "topic": "get/power_factors"})
    frequency: float = field(default=0, metadata={"topic": "get/frequency"})
    daily_exported: float = field(default=0, metadata={"topic": "get/daily_exported"})
    daily_imported: float = field(default=0, metadata={"topic": "get/daily_imported"})
    imported: float = field(default=0, metadata={"topic": "get/imported"})
    exported: float = field(default=0, metadata={"topic": "get/exported"})
    fault_state: int = field(default=0, metadata={"topic": "get/fault_state"})
    fault_str: str = field(default=NO_ERROR, metadata={"topic": "get/fault_str"})
    power: float = field(default=0, metadata={"topic": "get/power"})
    local_power: float = field(default=0, metadata={"topic": "get/local_power"})
    serial_number: Optional[str] = field(default=None, metadata={"topic": "get/serial_number"})


def get_factory() -> Get:
    return Get()


@dataclass
class Set:
    error_timer: Optional[float] = field(default=None, metadata={"topic": "set/error_timer"})
    reserved_surplus: float = field(default=0, metadata={"topic": "set/reserved_surplus"})
    released_surplus: float = field(default=0, metadata={"topic": "set/released_surplus"})
    raw_power_left: Optional[float] = 0
    raw_currents_left: List[float] = field(default_factory=currents_list_factory)

    # Bidi Entladung
    raw_exported_power_left: Optional[float] = 0
    raw_exported_currents_left: List[float] = field(default_factory=currents_list_factory)

    surplus_power_left: float = 0


def set_factory() -> Set:
    return Set()


@dataclass
class CounterData:
    config: Config = field(default_factory=config_factory)
    get: Get = field(default_factory=get_factory)
    set: Set = field(default_factory=set_factory)


@dataclass(frozen=True)
class SwitchOffTexts:
    stop: str
    waiting: str
    waiting_min_interval: str
    no_stop: str
    exceeded: str
    not_charging: str


@dataclass(frozen=True)
class SwitchOnTexts:
    fallen_below: str
    waiting: str
    not_exceeded: str
    expired: str
    max_phases: str = ""
    feed_in_limit_note: str = ""


class Counter:
    def __init__(self, index):
        try:
            self.data = CounterData()
            self.num = index
        except Exception:
            log.exception("Fehler in der Zähler-Klasse von "+str(self.num))

    def setup_counter(self):
        # Zählvariablen vor dem Start der Regelung zurücksetzen
        try:
            loadmanagement_available = self._get_loadmanagement_state()
            self._set_current_left(loadmanagement_available)
            self._set_power_left(loadmanagement_available)
        except Exception:
            log.exception("Fehler in der Zähler-Klasse von "+str(self.num))

    # tested
    def _get_loadmanagement_state(self) -> bool:
        # Wenn der Zähler keine Werte liefert, darf nicht geladen werden.
        connected_cps = data.data.counter_all_data.get_loads_of_counter(f'counter{self.num}')
        if self.data.get.fault_state == FaultStateLevel.ERROR:
            if self.data.set.error_timer is None:
                self.data.set.error_timer = timecheck.create_timestamp()
                return True
            elif timecheck.check_timestamp(self.data.set.error_timer, COMPONENT_ERROR_DURATION) is False:
                for cp in connected_cps:
                    if self.num == data.data.counter_all_data.get_id_evu_counter():
                        data.data.cp_data[cp].set_state_and_log(
                            f"Fehler beim Auslesen des Zählers {get_component_name_by_id(self.num)}. Es wird eine "
                            f"maximale Leistung von {self.data.config.max_power_errorcase/1000} kW genutzt.")
                    else:
                        data.data.cp_data[cp].set_state_and_log(
                            f"Fehler beim Auslesen des Zählers {get_component_name_by_id(self.num)}. Es werden"
                            f" maximal Ströme von {[int(round(self.data.config.max_power_errorcase/230/3, 0))]*3} A"
                            " genutzt.")
                return False
            else:
                return True
        else:
            self.data.set.error_timer = None
            return True

    # tested

    def _set_current_left(self, loadmanagement_available: bool) -> None:
        """ Ermittelt getrennt die verbleibenden Ströme für Laden und Entladen.
            Ladende CPs werden bei der Bezugsreserve berücksichtigt.
            Entladende CPs bei der Einspeisereserve.
            -> Einspeisung erhöht die verbleibenden Ströme für Laden
            -> Bezug erhöht die verbleibenden Ströme für Entladen
        """
        if loadmanagement_available:
            currents_raw = self.data.get.currents
            currents_exported_raw = self.data.get.currents

            load_keys = data.data.counter_all_data.get_loads_of_counter(f"counter{self.num}")
            for load_key in load_keys:
                if "cp" in load_key:
                    load = data.data.cp_data[load_key]
                else:
                    load = data.data.consumer_data[load_key]
                    # Wenn der Verbraucher nicht angesteuert werden darf, im LM als nicht veränderbaren Verbrauch
                    # berücksichtigen.
                    if load.data.set.switch_interval_elapsed is False:
                        log.debug(f"Verbraucher {load.num} als unveränderlichen Verbrauch im LM "
                                  f"mit {load.data.get.power}W berücksichtigt.")
                        continue
                try:
                    element_current = convert_cp_currents_to_evu_currents(
                        load.data.config.phase_1,
                        load.data.get.currents)
                except KeyError:
                    element_current = [load.get_mean_current()]*3
                # Vorzeichen anhand der Gesamtleistung entscheiden, nicht anhand einzelner Phasenströme
                # (min(element_current) < 0): bei ein-/zweiphasigem Laden zeigen ungenutzte Phasen oft ein
                # geringes negatives Messrauschen (zB -0.05A), das sonst den ganzen Load faelschlich als
                # Einspeisung einordnet - der eigene Ladestrom wird dann nirgends von currents_raw
                # abgezogen und das Lastmanagement haelt die eigene Ladung faelschlich fuer Fremdlast.
                if load.data.get.power < 0:
                    # nur Hausverbraucher ohne Einspeisung
                    currents_exported_raw = list(map(operator.sub, currents_exported_raw, element_current))
                else:
                    # nur Hausverbraucher und Einspeisung
                    currents_raw = list(map(operator.sub, currents_raw, element_current))

            raw_currents_left = list(map(operator.sub, self.data.config.max_currents, currents_raw))
            raw_exported_currents_left = list(map(operator.add, self.data.config.max_currents, currents_exported_raw))

            if min(raw_currents_left) < 0:
                log.debug(
                    f"Verbleibende Ströme Laden: "
                    f"{raw_currents_left}, Überbelastung wird durch Hausverbrauch verursacht")
                raw_currents_left = [max(raw_currents_left[i], 0) for i in range(0, 3)]

            if min(raw_exported_currents_left) < 0:
                log.debug(("Verbleibende Ströme Entladen: "
                           f"{raw_exported_currents_left}, Überbelastung wird durch Einspeisung verursacht"))
                raw_exported_currents_left = [max(raw_exported_currents_left[i], 0) for i in range(0, 3)]

            self.data.set.raw_currents_left = raw_currents_left
            self.data.set.raw_exported_currents_left = raw_exported_currents_left
            log.info(f'Verbleibende Ströme an Zähler {self.num}: {self.data.set.raw_currents_left}A')
            log.info((f'Verbleibende exportierte Ströme an Zähler {self.num}: '
                      f'{self.data.set.raw_exported_currents_left}A'))
        else:
            self.data.set.raw_currents_left = [self.data.config.max_power_errorcase/230/3]*3
            self.data.set.raw_exported_currents_left = [self.data.config.max_power_errorcase/230/3]*3
            log.info(f'Verbleibende Ströme an Zähler {self.num} (Fehlerfall): {self.data.set.raw_currents_left}A')

    # tested

    def get_unbalanced_load_exceeding(self, raw_currents_left: List[float]) -> List[float]:
        """gibt eine Liste zurück, die für jede Phase angibt, um wie viel Ampere die Schieflast überschritten wurde.
        So können gezielt Fahrzeuge reduziert werden, die auf dieser/n Phase(n) laden. Die Phase mit dem höchsten
        verfügbaren Strom (geringster vorhandener Strom) kann nicht beeinflusst werden, daher wird diese als Basis
        für die Berechnung verwendet."""
        max_exceeding = [0.0]*3
        if (f'counter{self.num}' == data.data.counter_all_data.get_evu_counter_str() and
                data.data.general_data.data.chargemode_config.unbalanced_load):
            for i in range(0, 3):
                unbalanced_load = max(raw_currents_left) - raw_currents_left[i]
                max_exceeding[i] = max(
                    unbalanced_load - data.data.general_data.data.chargemode_config.unbalanced_load_limit, 0)
        return max_exceeding

    def _set_power_left(self, loadmanagement_available: bool) -> None:
        if f'counter{self.num}' == data.data.counter_all_data.get_evu_counter_str():
            if loadmanagement_available:
                power_raw = self.data.get.power
                power_exported_raw = self.data.get.power
                for cp in data.data.cp_data.values():
                    if cp.data.get.power < 0:
                        power_exported_raw -= cp.data.get.power
                        continue
                    power_raw -= cp.data.get.power
                for consumer in data.data.consumer_data.values():
                    # Wenn der Verbraucher nicht angesteuert werden darf, im LM als nicht veränderbaren Verbrauch
                    # berücksichtigen.
                    if consumer.data.set.switch_interval_elapsed:
                        # consumer.data.get.power ist bereits durch Consumer.update() auf den Fehlerfall
                        # abgebildet (0 nach COMPONENT_ERROR_DURATION s andauerndem Fehler).
                        power_raw -= consumer.data.get.power
                    else:
                        log.debug(f"Verbraucher {consumer.num} als unveränderlichen Verbrauch im LM "
                                  f"mit {consumer.data.get.power}W berücksichtigt.")
                self.data.set.raw_power_left = self.data.config.max_total_power - power_raw
                self.data.set.raw_exported_power_left = self.data.config.max_total_power + power_exported_raw
                log.info(f'Verbleibende Leistung an Zähler {self.num}: {self.data.set.raw_power_left}W')
                log.info((f'Verbleibende exportierte Leistung an Zähler {self.num}: '
                          f'{self.data.set.raw_exported_power_left}W'))
            else:
                self.data.set.raw_power_left = self.data.config.max_power_errorcase
                self.data.set.raw_exported_power_left = self.data.config.max_power_errorcase
                log.info(f'Verbleibende Leistung an Zähler {self.num} (Fehlerfall): {self.data.set.raw_power_left}W')
                log.info((f'Verbleibende exportierte Leistung an Zähler {self.num} (Fehlerfall): '
                          f'{self.data.set.raw_exported_power_left}W'))
        else:
            # Bestehender Konfigurationsschlüssel; die Grenze gilt für Bezug und Einspeisung.
            limit = self.data.config.max_import_power
            if limit <= 0:
                self.data.set.raw_power_left = None
                self.data.set.raw_exported_power_left = None
            elif not loadmanagement_available:
                fallback = min(limit, self.data.config.max_power_errorcase)
                self.data.set.raw_power_left = fallback
                self.data.set.raw_exported_power_left = fallback
            else:
                power_raw = self.data.get.power
                power_exported_raw = self.data.get.power
                for load_key in data.data.counter_all_data.get_loads_of_counter(f"counter{self.num}"):
                    if load_key.startswith("cp"):
                        power = data.data.cp_data[load_key].data.get.power
                        if power < 0:
                            power_exported_raw -= power
                        else:
                            power_raw -= power
                    else:
                        consumer = data.data.consumer_data[load_key]
                        if consumer.data.set.switch_interval_elapsed:
                            power_raw -= consumer.data.get.power
                self.data.set.raw_power_left = limit - power_raw
                self.data.set.raw_exported_power_left = limit + power_exported_raw
            if self.data.set.raw_power_left is not None:
                log.info(f'Verbleibende Bezugsleistung an Zähler {self.num}: {self.data.set.raw_power_left}W')
                log.info((f'Verbleibende Einspeiseleistung an Zähler {self.num}: '
                          f'{self.data.set.raw_exported_power_left}W'))

    def update_values_left(self, diffs, cp_voltage: float) -> None:
        self._update_raw_values(diffs, cp_voltage, surplus=False)

    def update_surplus_values_left(self, diffs, cp_voltage: float) -> None:
        self._update_raw_values(diffs, cp_voltage, surplus=True)

    def has_local_power_limit(self) -> bool:
        return (self.data.config.max_import_power > 0 and
                f"counter{self.num}" != data.data.counter_all_data.get_evu_counter_str())

    def _update_raw_values(self, diffs, cp_voltage: float, surplus: bool = False) -> None:
        # Mittelwert der Spannungen verwenden, um Phasenverdrehung zu kompensieren
        # (Probleme bei einphasig angeschlossenen Wallboxen)
        self.data.set.raw_currents_left = list(map(operator.sub, self.data.set.raw_currents_left, diffs))
        self.data.set.raw_exported_currents_left = list(
            map(operator.add, self.data.set.raw_exported_currents_left, diffs))
        if self.data.set.raw_power_left is not None:
            self.data.set.raw_power_left -= sum([c * cp_voltage for c in diffs])
        if self.data.set.raw_exported_power_left is not None:
            self.data.set.raw_exported_power_left += sum([c * cp_voltage for c in diffs])

        if surplus:
            if self.data.set.surplus_power_left is not None:
                self.data.set.surplus_power_left -= sum([c * cp_voltage for c in diffs])
            log.debug(f'Zähler {self.num}: {self.data.set.raw_currents_left}A verbleibende Ströme, '
                      f'{self.data.set.surplus_power_left}W verbleibender Überschuss')
        else:
            log.debug(f'Zähler {self.num}: {self.data.set.raw_currents_left}A verbleibende Ströme, '
                      f'{self.data.set.raw_exported_currents_left}A verbleibende exportierte Ströme, '
                      f'{self.data.set.raw_power_left}W verbleibende Leistung, '
                      f'{self.data.set.raw_exported_power_left}W verbleibende exportierte Leistung')

    def calc_surplus(self):
        # reservierte Leistung wird nicht berücksichtigt, weil diese noch verwendet werden kann, bis die EV
        # eingeschaltet werden. Es darf bloß nicht für zu viele zB die Einschaltverzögerung gestartet werden.
        disengageable_smarthome_power = data.data.counter_all_data.data.set.disengageable_smarthome_power
        evu_counter = data.data.counter_all_data.get_evu_counter()
        bat_surplus = data.data.bat_all_data.power_for_bat_charging()
        surplus = evu_counter.data.get.power - bat_surplus - disengageable_smarthome_power
        return surplus

    def calc_raw_surplus(self) -> float:
        # reservierte Leistung wird nicht berücksichtigt, weil diese noch verwendet werden kann, bis die EV
        # eingeschaltet werden. Es darf bloß nicht für zu viele zB die Einschaltverzögerung gestartet werden.
        evu_counter = data.data.counter_all_data.get_evu_counter()
        bat_surplus = data.data.bat_all_data.power_for_bat_charging()
        disengageable_smarthome_power = data.data.counter_all_data.data.set.disengageable_smarthome_power
        raw_power_left = evu_counter.data.set.raw_power_left
        max_power = evu_counter.data.config.max_total_power
        surplus = raw_power_left - max_power + bat_surplus + disengageable_smarthome_power
        ranged_surplus = surplus + self._control_range_offset()
        return ranged_surplus

    def get_control_range_state(self) -> ControlRangeState:
        control_range_low = data.data.general_data.data.chargemode_config.surplus.control_range[0]
        control_range_high = data.data.general_data.data.chargemode_config.surplus.control_range[1]
        surplus = (data.data.counter_all_data.get_evu_counter().data.get.power
                   + data.data.general_data.get_feed_in_yield())
        if control_range_low > surplus:
            return ControlRangeState.BELOW
        elif surplus > control_range_high:
            return ControlRangeState.ABOVE
        else:
            return ControlRangeState.MIDDLE

    def _control_range_offset(self) -> float:
        if data.data.bat_all_data.data.set.regulate_up:
            # Regelmodus ignorieren, denn mit Regelmodus Bezug kann keine Einspeisung für den Speicher erzeugt werden.
            return 0
        control_range_low = data.data.general_data.data.chargemode_config.surplus.control_range[0]
        control_range_high = data.data.general_data.data.chargemode_config.surplus.control_range[1]
        control_range_center = control_range_high - (control_range_high - control_range_low) / 2
        range_offset = control_range_center
        log.debug(f"Anpassen des Regelbereichs {range_offset}W")
        return range_offset

    def get_usable_surplus(self) -> float:
        # verbleibender EVU-Überschuss unter Berücksichtigung der Einspeisegrenze und Speicherleistung
        return (-self.calc_surplus() + self.data.set.released_surplus -
                self.data.set.reserved_surplus - data.data.general_data.get_feed_in_yield())

    SWITCH_ON_TEXTS_CP = SwitchOnTexts(
        fallen_below="Einschaltschwelle während der Wartezeit unterschritten.",
        waiting="Die Ladung wird gestartet, sobald in {} die Wartezeit abgelaufen ist.",
        not_exceeded=("Die Ladung kann nicht gestartet werden, da die Einschaltschwelle nicht erreicht "
                      "wird."),
        expired="Einschaltschwelle für die Dauer der Wartezeit überschritten.",
        max_phases="Der Überschuss ist ausreichend, um direkt mit {} Phasen zu laden.",
        feed_in_limit_note=" Die Einspeisegrenze wird berücksichtigt.",
    )
    SWITCH_ON_TEXTS_CONSUMER = SwitchOnTexts(
        fallen_below="Einschaltschwelle während der Wartezeit unterschritten.",
        waiting="Der Betrieb wird gestartet, sobald in {} die Wartezeit abgelaufen ist.",
        not_exceeded=("Der Betrieb kann nicht gestartet werden, da die Einschaltschwelle nicht erreicht "
                      "wird."),
        expired="Einschaltschwelle für die Dauer der Wartezeit überschritten.",
    )

    def _get_switch_on_texts(self, load: Load) -> SwitchOnTexts:
        if isinstance(load, Chargepoint):
            return self.SWITCH_ON_TEXTS_CP
        return self.SWITCH_ON_TEXTS_CONSUMER

    def calc_switch_on_power(self, switch_on_threshold: float) -> Tuple[float, float]:
        surplus = self.calc_raw_surplus() - self.data.set.reserved_surplus
        surplus_config = data.data.general_data.data.chargemode_config.surplus

        if surplus_config.feed_in_limit:
            threshold = surplus_config.feed_in_yield
        else:
            threshold = switch_on_threshold

        return surplus, threshold

    def get_pv_config_py_load(self, load: Load) -> Tuple[float, float, float]:
        surplus_config = data.data.general_data.data.chargemode_config.surplus
        if isinstance(load, Chargepoint):
            control_parameter = load.data.control_parameter
            switch_on_delay = surplus_config.vehicle.switch_on_delay
            switch_on_threshold = surplus_config.vehicle.switch_on_threshold * control_parameter.phases
            power_to_reserve = surplus_config.vehicle.switch_on_threshold*control_parameter.phases
        else:
            switch_on_delay = surplus_config.consumer.switch_on_delay
            switch_on_threshold = (load.data.control_parameter.required_current *
                                   230 *
                                   load.data.control_parameter.phases)
            power_to_reserve = switch_on_threshold
        return switch_on_delay, switch_on_threshold, power_to_reserve

    def switch_on_threshold_reached(self, load: Load) -> None:
        try:
            message = None
            texts = self._get_switch_on_texts(load)
            control_parameter = load.data.control_parameter
            surplus_config = data.data.general_data.data.chargemode_config.surplus
            timestamp_switch_on_off = control_parameter.timestamp_switch_on_off
            switch_on_delay, switch_on_threshold, power_to_reserve = self.get_pv_config_py_load(load)

            surplus, threshold = self.calc_switch_on_power(switch_on_threshold)
            if control_parameter.state == ChargepointState.SWITCH_ON_DELAY:
                # Wurde die Einschaltschwelle erreicht? Reservierte Leistung aus all_surplus herausrechnen,
                # da diese Leistung ja schon reserviert wurde, als die Einschaltschwelle erreicht wurde.
                if surplus + power_to_reserve <= threshold:
                    # Einschaltschwelle wurde unterschritten, Timer zurücksetzen
                    timestamp_switch_on_off = None
                    self.data.set.reserved_surplus -= power_to_reserve
                    message = texts.fallen_below
                    control_parameter.state = ChargepointState.NO_CHARGING_ALLOWED
            else:
                # Timer starten
                if (surplus >= threshold) and ((surplus_config.feed_in_limit and self.data.set.reserved_surplus == 0) or
                                               not surplus_config.feed_in_limit):
                    timestamp_switch_on_off = timecheck.create_timestamp()
                    self.data.set.reserved_surplus += power_to_reserve
                    message = texts.waiting.format(timecheck.convert_timestamp_delta_to_time_string(
                        timestamp_switch_on_off, switch_on_delay))

                    if surplus_config.feed_in_limit:
                        message += texts.feed_in_limit_note
                    control_parameter.state = ChargepointState.SWITCH_ON_DELAY
                else:
                    # Einschaltschwelle nicht erreicht
                    message = texts.not_exceeded

            if timestamp_switch_on_off != control_parameter.timestamp_switch_on_off:
                control_parameter.timestamp_switch_on_off = timestamp_switch_on_off
            load.set_state_and_log(message)
        except Exception:
            log.exception("Fehler im allgemeinen PV-Modul")

    def switch_on_timer_expired(self, load: Load) -> None:
        """ prüft, ob die Einschaltschwelle erreicht wurde, reserviert Leistung und gibt diese frei
        bzw. stoppt die Freigabe wenn die Ausschaltschwelle und -verzögerung erreicht wurde.

        Erst wenn für eine bestimmte Zeit eine bestimmte Grenze über/unter-
        schritten wurde, wird die Ladung gestartet/gestoppt. So wird häufiges starten/stoppen
        vermieden. Die Grenzen aus den Einstellungen sind als Deltas zu verstehen, die absoluten
        Schaltpunkte ergeben sich ggf noch aus der Einspeisegrenze.
        """
        try:
            msg = None
            texts = self._get_switch_on_texts(load)
            switch_on_delay, _, power_to_reserve = self.get_pv_config_py_load(load)
            control_parameter = load.data.control_parameter
            # Timer ist noch nicht abgelaufen
            if timecheck.check_timestamp(control_parameter.timestamp_switch_on_off,
                                         switch_on_delay):
                msg = texts.waiting.format(timecheck.convert_timestamp_delta_to_time_string(
                    control_parameter.timestamp_switch_on_off, switch_on_delay))
            # Timer abgelaufen
            else:
                control_parameter.timestamp_switch_on_off = None
                self.data.set.reserved_surplus -= power_to_reserve
                msg = texts.expired
                control_parameter.state = ChargepointState.WAIT_FOR_USING_PHASES

                if isinstance(load, Chargepoint):
                    charging_ev_data = load.data.set.charging_ev_data
                    # bei ausreichend Überschuss direkt mit max. Phasen laden
                    ev_template = charging_ev_data.ev_template
                    max_phases_power = ev_template.data.min_current * ev_template.data.max_phases * 230
                    if (control_parameter.submode == Chargemode.PV_CHARGING and
                        load.data.set.charge_template.data.chargemode.pv_charging.phases_to_use == 0 and
                            load.hw_supports_phase_switch() and
                            self.get_usable_surplus() > max_phases_power):
                        control_parameter.phases = ev_template.data.max_phases
                        msg += texts.max_phases.format(ev_template.data.max_phases)
                elif isinstance(load, Consumer):
                    control_parameter.state = ChargepointState.CHARGING_ALLOWED
            load.set_state_and_log(msg)
        except Exception:
            log.exception("Fehler im allgemeinen PV-Modul")

    SWITCH_OFF_TEXTS_CP = SwitchOffTexts(
        stop="Ladevorgang nach Ablauf der Wartezeit gestoppt.",
        waiting="Ladevorgang wird nach Ablauf der Wartezeit in {} gestoppt.",
        waiting_min_interval="Ladevorgang wird nach Ablauf des minimalen Regelintervalls in {} gestoppt.",
        no_stop=("Der Ladevorgang wird trotz fehlenden Überschusses nicht gestoppt, da in dem Fahrzeug-Profil "
                 "die Einstellung 'Ladung aktiv halten' aktiviert ist."),
        exceeded="Abschaltschwelle während der Verzögerung überschritten.",
        not_charging=("Da das EV nicht lädt und die Abschaltschwelle erreicht wird, "
                      "wird die Ladefreigabe sofort entzogen."),
    )
    SWITCH_OFF_TEXTS_CONSUMER = SwitchOffTexts(
        stop="Verbraucher nach Ablauf der Wartezeit gestoppt.",
        waiting="Verbraucher wird nach Ablauf der Wartezeit in {} gestoppt.",
        waiting_min_interval="Betrieb wird nach Ablauf des minimalen Regelintervalls in {} gestoppt.",
        no_stop="Der Betrieb wird trotz fehlenden Überschusses nicht gestoppt.",
        exceeded="Abschaltschwelle während der Verzögerung überschritten.",
        not_charging=("Da der Verbraucher nicht aktiv ist und die Abschaltschwelle erreicht wird, "
                      "wird die Freigabe sofort entzogen."),
    )

    def _get_switch_off_texts(self, load: Load) -> SwitchOffTexts:
        if isinstance(load, Chargepoint):
            return self.SWITCH_OFF_TEXTS_CP
        return self.SWITCH_OFF_TEXTS_CONSUMER

    def _get_switch_off_delay_by_load(self, load: Load) -> float:
        if isinstance(load, Chargepoint):
            return data.data.general_data.data.chargemode_config.surplus.vehicle.switch_off_delay
        else:
            return data.data.general_data.data.chargemode_config.surplus.consumer.switch_off_delay

    def switch_off_check_timer(self, load: Load) -> None:
        try:
            msg = None
            texts = self._get_switch_off_texts(load)
            control_parameter = load.data.control_parameter
            switch_off_delay = self._get_switch_off_delay_by_load(load)

            if control_parameter.timestamp_switch_on_off is not None:
                if (isinstance(load, Consumer) and
                        timecheck.create_timestamp() < (load.data.set.timestamp_last_current_set
                                                        + load.data.config.min_interval)):
                    msg = texts.waiting_min_interval.format(timecheck.convert_timestamp_delta_to_time_string(
                        load.data.set.timestamp_last_current_set, load.data.config.min_interval))
                elif not timecheck.check_timestamp(
                        control_parameter.timestamp_switch_on_off,
                        switch_off_delay):
                    control_parameter.timestamp_switch_on_off = None
                    self.data.set.released_surplus -= load.data.set.required_power
                    msg = texts.stop
                    control_parameter.state = ChargepointState.NO_CHARGING_ALLOWED
                else:
                    msg = texts.waiting.format(timecheck.convert_timestamp_delta_to_time_string(
                        control_parameter.timestamp_switch_on_off, switch_off_delay))
            load.set_state_and_log(msg)
        except Exception:
            log.exception("Fehler im allgemeinen PV-Modul")

    def _get_switch_off_threshold_by_load(self, load: Load) -> int:
        if isinstance(load, Chargepoint):
            return data.data.general_data.data.chargemode_config.surplus.vehicle.switch_off_threshold
        else:
            return data.data.general_data.data.chargemode_config.surplus.consumer.switch_off_threshold

    def calc_switch_off_threshold(self, load: Load) -> float:
        surplus_config = data.data.general_data.data.chargemode_config.surplus
        control_parameter = load.data.control_parameter
        if surplus_config.feed_in_limit:
            # Der EVU-Überschuss muss ggf um die Einspeisegrenze bereinigt werden.
            # Wnn die Leistung nicht Einspeisegrenze + Einschaltschwelle erreicht, darf die Ladung nicht pulsieren.
            # Abschaltschwelle um Einschaltschwelle reduzieren.
            threshold = (-surplus_config.feed_in_yield
                         + surplus_config.vehicle.switch_on_threshold*control_parameter.phases)
        else:
            threshold = self._get_switch_off_threshold_by_load(load)
        return threshold

    def calc_switch_off(self, load: Load) -> Tuple[float, float]:
        switch_off_power = self.calc_surplus() - self.data.set.released_surplus
        threshold = self.calc_switch_off_threshold(load)
        log.debug(f'LP{load.num} Switch-Off-Threshold prüfen: {switch_off_power}W, Schwelle: {threshold}W, '
                  f'freigegebener Überschuss {self.data.set.released_surplus}W')
        return switch_off_power, threshold

    def switch_off_check_threshold(self, load: Load) -> bool:
        """ prüft, ob die Abschaltschwelle erreicht wurde und startet die Abschaltverzögerung.
        Ist die Abschaltverzögerung bereits aktiv, wird geprüft, ob die Abschaltschwelle wieder
        unterschritten wurde, sodass die Verzögerung wieder gestoppt wird.
        """
        charge = True
        msg = None
        texts = self._get_switch_off_texts(load)
        if isinstance(load, Chargepoint):
            nominal_difference = load.data.set.charging_ev_data.ev_template.data.nominal_difference
        else:
            nominal_difference = 0
        switch_off_delay = self._get_switch_off_delay_by_load(load)
        control_parameter = load.data.control_parameter
        timestamp_switch_on_off = control_parameter.timestamp_switch_on_off

        power_in_use, threshold = self.calc_switch_off(load)
        if control_parameter.state == ChargepointState.SWITCH_OFF_DELAY:
            # Wenn automatische Phasenumschaltung aktiv, die Umschaltung abwarten, bevor die Abschaltschwelle
            # greift.
            if control_parameter.state == ChargepointState.PHASE_SWITCH_DELAY:
                timestamp_switch_on_off = None
                self.data.set.released_surplus -= load.data.set.required_power
                log.info("Abschaltverzögerung gestoppt, da die Verzögerung für die Phasenumschaltung aktiv ist. " +
                         "Diese wird abgewartet, bevor die Abschaltverzögerung gestartet wird.")
            # Wurde die Abschaltschwelle erreicht?
            # Eigene Leistung aus der freigegebenen Leistung herausrechnen.
            if power_in_use + load.data.set.required_power < threshold:
                timestamp_switch_on_off = None
                self.data.set.released_surplus -= load.data.set.required_power
                msg = texts.exceeded
                control_parameter.state = ChargepointState.CHARGING_ALLOWED
        else:
            # Wurde die Abschaltschwelle ggf. durch die Verzögerung anderer LP erreicht?
            min_current = (load.data.control_parameter.min_current + nominal_difference)
            switch_off_condition = (power_in_use > threshold or
                                    # Wenn der Speicher hochregeln soll, muss auch abgeschaltet werden.
                                    (self.calc_raw_surplus() <= 0 and
                                     data.data.bat_all_data.data.set.regulate_up and
                                     # Einen nach dem anderen abschalten, bis Ladeleistung des Speichers erreicht ist
                                     # und wieder eingespeist wird.
                                     self.data.set.reserved_surplus == 0))
            if (switch_off_condition and (isinstance(load, Consumer) or
                                          load.get_mean_current() <= min_current)):
                if load.is_charging_stop_allowed():
                    # EV, die ohnehin nicht laden, wird direkt die Ladefreigabe entzogen.
                    # Würde man required_power vom released_evu_surplus subtrahieren, würden keine anderen EVs
                    # abgeschaltet werden und nach der Abschaltverzögerung des nicht ladenden EVs wäre die
                    # Abschaltschwelle immer noch überschritten. Würde man die tatsächliche Leistung von
                    # released_evu_surplus subtrahieren, würde released_evu_surplus nach Ablauf der Verzögerung
                    # nicht 0 sein, wenn sich die Ladeleistung zwischendurch verändert hat.
                    if load.data.get.charge_state is False:
                        charge = False
                        msg = texts.not_charging
                        control_parameter.state = ChargepointState.NO_CHARGING_ALLOWED
                    else:
                        timestamp_switch_on_off = timecheck.create_timestamp()
                        # merken, dass ein LP verzögert wird, damit nicht zu viele LP verzögert werden.
                        self.data.set.released_surplus += load.data.set.required_power
                        msg = texts.waiting.format(timecheck.convert_timestamp_delta_to_time_string(
                            timestamp_switch_on_off, switch_off_delay))
                        control_parameter.state = ChargepointState.SWITCH_OFF_DELAY
                    # Die Abschaltschwelle wird immer noch überschritten und es sollten weitere LP abgeschaltet
                    # werden.
                else:
                    msg = texts.no_stop
        if timestamp_switch_on_off != control_parameter.timestamp_switch_on_off:
            control_parameter.timestamp_switch_on_off = timestamp_switch_on_off
        load.set_state_and_log(msg)
        return charge

    def reset_switch_on_off(self, load: Load):
        try:
            if load.data.control_parameter.timestamp_switch_on_off is not None:
                load.data.control_parameter.timestamp_switch_on_off = None
                evu_counter = data.data.counter_all_data.get_evu_counter()
                # Reservierungen nur zurücknehmen, wenn wirklich ein Verzögerungszustand aktiv war.
                state = load.data.control_parameter.state
                if state in (ChargepointState.SWITCH_ON_DELAY, ChargepointState.SWITCH_OFF_DELAY):
                    surplus_config = data.data.general_data.data.chargemode_config.surplus
                    if isinstance(load, Chargepoint):
                        if state == ChargepointState.SWITCH_ON_DELAY:
                            threshold = surplus_config.vehicle.switch_on_threshold * load.data.set.phases_to_use
                        else:
                            threshold = surplus_config.vehicle.switch_on_threshold * load.data.control_parameter.phases
                    else:
                        threshold = (load.data.control_parameter.required_current *
                                     230 *
                                     load.data.control_parameter.phases)

                    if state == ChargepointState.SWITCH_ON_DELAY:
                        evu_counter.data.set.reserved_surplus = max(
                            0,
                            evu_counter.data.set.reserved_surplus - threshold,
                        )
                    else:
                        evu_counter.data.set.released_surplus = max(
                            0,
                            evu_counter.data.set.released_surplus - threshold,
                        )
                load.data.control_parameter.state = ChargepointState.NO_CHARGING_ALLOWED
        except Exception:
            log.exception("Fehler im allgemeinen PV-Modul")

    def reset_pv_data(self):
        """ setzt die Daten zurück, die über mehrere Regelzyklen genutzt werden.
        """
        try:
            if self.data.set.reserved_surplus != 0 or self.data.set.released_surplus != 0:
                log.info(
                    f"PV-Algorithmus-Werte werden zurückgesetzt: reservierter Überschuss "
                    f"{self.data.set.reserved_surplus}W, freigegebener Überschuss "
                    f"{self.data.set.released_surplus}W."
                )
            self.data.set.reserved_surplus = 0
            self.data.set.released_surplus = 0
        except Exception:
            log.exception("Fehler im allgemeinen PV-Modul")


def limit_raw_power_left_to_surplus(surplus: float) -> None:
    for counter in data.data.counter_data.values():
        # PV-Überschuss gilt systemweit; lokale Bezugsgrenzen stehen separat in raw_power_left.
        counter.data.set.surplus_power_left = surplus
        log.debug(f'Zähler {counter.num}: Begrenzung der verbleibenden Leistung auf '
                  f'{counter.data.set.surplus_power_left}W')


def set_raw_surplus_power_left() -> None:
    """ Bei surplus power left ist auch Leistung drin, die Autos zugeteilt bekommen, aber nicht ziehen und dann wird
    ins Netz eingespeist.
    beim Bidi-Laden den Regelmodus rausrechnen, da sonst zum Regelmodus und nicht zum Nullpunkt geregelt wird.
    """
    grid_counter = data.data.counter_all_data.get_evu_counter()
    bidi_power = 0
    chargepoint_by_chargemodes = get_loads_by_chargemodes(CONSIDERED_CHARGE_MODES_BIDI_DISCHARGE)
    for cp in chargepoint_by_chargemodes:
        bidi_power += cp.data.get.power
    grid_counter.data.set.surplus_power_left = grid_counter.data.get.power * -1 + bidi_power
    log.debug(f"Nullpunktanpassung {grid_counter.data.set.surplus_power_left}W")
