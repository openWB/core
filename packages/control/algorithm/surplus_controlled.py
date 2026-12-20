import logging
from typing import List, Tuple, Final, Union

from control import data
from control.algorithm import common
from control.algorithm.chargemodes import (CONSIDERED_CHARGE_MODES_BIDI_DISCHARGE, CONSIDERED_CHARGE_MODES_PV_ONLY,
                                           CONSIDERED_CHARGE_MODES_SURPLUS)
from control.algorithm.filter_chargepoints import (filter_grouped_loads_by_mode_and_counter,
                                                   filter_loads_by_chargemodes, filtered_loads_to_str,
                                                   get_loads_by_chargemodes, get_preferenced_load_charging)
from control.chargepoint.charging_type import ChargingType
from control.chargepoint.chargepoint import Chargepoint
from control.chargepoint.chargepoint_state import ChargepointState, CHARGING_STATES
from control.consumer.consumer import Consumer
from control.counter import ControlRangeState, Counter
from control.limiting_value import LoadmanagementLimit
from control.load_protocol import Load
from control.loadmanagement import LimitingValue, Loadmanagement
from helpermodules.phase_handling import voltages_mean


log = logging.getLogger(__name__)

MAX_EVSE_CURRENT_CHANGE: Final[float] = 2  # Ampere


class SurplusControlled:

    def __init__(self) -> None:
        pass

    def set_surplus_current(self, grouped_loads: List[Load]) -> None:
        common.reset_current_by_chargemode(grouped_loads, CONSIDERED_CHARGE_MODES_SURPLUS)
        for counter in common.counter_generator():
            preferenced_loads, preferenced_loads_without_set_current = get_preferenced_load_charging(
                filter_grouped_loads_by_mode_and_counter(grouped_loads,
                                                         CONSIDERED_CHARGE_MODES_SURPLUS,
                                                         f"counter{counter.num}"))
            self._set(preferenced_loads, counter)
            if preferenced_loads_without_set_current:
                for cp in preferenced_loads_without_set_current:
                    cp.data.set.current = cp.data.set.target_current
        for load in filter_loads_by_chargemodes(grouped_loads, CONSIDERED_CHARGE_MODES_SURPLUS):
            if isinstance(load, Chargepoint) and load.data.control_parameter.state in CHARGING_STATES:
                self._fix_deviating_evse_current(load)

    def _set(self,
             loads: List[Load],
             counter: Counter) -> None:
        if len(loads) > 0:
            log.info(f"Zähler {counter.num}, Verbraucher {filtered_loads_to_str(loads)}")
        common.update_raw_data(loads, surplus=True)
        while len(loads):
            load = loads[0]
            missing_currents, counts = common.get_missing_currents_left(loads)
            available_currents, limit = Loadmanagement().get_available_currents_surplus(
                missing_currents,
                voltages_mean(load.data.get.voltages),
                counter,
                load
            )
            # im PV-Laden wird der Strom immer durch die Leistung begrenzt
            if limit.limiting_value is not None and limit.limiting_value != LimitingValue.POWER:
                load.data.control_parameter.limit = limit
            available_for_cp = common.available_current_for_load(load, counts, available_currents, missing_currents)
            if counter.get_control_range_state() == ControlRangeState.MIDDLE:
                surplus_config = data.data.general_data.data.chargemode_config.surplus
                dif_to_old_current = available_for_cp + load.data.set.target_current - load.data.set.current_prev
                # Wenn die Differenz zwischen altem und neuem Soll-Strom größer als der Regelbereich ist, trotzdem
                # nachregeln, auch wenn der Regelbereich eingehalten wird. Sonst würde zB nicht berücksichtigt
                # werden,wenn noch ein Fahrzeug dazu kommt.
                if ((surplus_config.control_range[1] - surplus_config.control_range[0]) /
                        (sum(counter.data.get.voltages) /
                            len(counter.data.get.voltages)) < abs(dif_to_old_current)):
                    current = available_for_cp
                else:
                    # Nicht mehr freigeben, wie das Lastmanagement vorgibt
                    current = min(load.data.set.current_prev - load.data.set.target_current, available_for_cp)
            else:
                current = available_for_cp

            current = common.get_current_to_set(load.data.set.current, current, load.data.set.target_current)
            self._set_loadmangement_message(current, limit, load)
            limited_current = limit_adjust_current(load, current)
            if limited_current > current and any(
                    data.data.counter_data[key].is_intermediate_counter()
                    for key in data.data.counter_all_data.get_counters_to_check(load.num)):
                # Die Rampe darf die lokale Zuteilung auch an übergeordneten Zählern nicht wieder erhöhen.
                limited_current = min(limited_current, current)
            common.set_current_counterdiff(
                load.data.set.target_current,
                limited_current,
                load,
                surplus=True)
            loads.pop(0)

    def _set_loadmangement_message(self,
                                   current: float,
                                   limit: LoadmanagementLimit,
                                   load: Load) -> None:
        # Strom muss an diesem Zähler geändert werden
        if ((load.data.set.current is None or round(current, 2) != round(load.data.set.current, 2)) and
                # Strom erreicht nicht die vorgegebene Stromstärke
                round(current, 2) != round(max(load.data.control_parameter.required_currents), 2) and
                limit.message is not None and
                # im PV-Laden wird der Strom immer durch die Leistung begrenzt
                limit.limiting_value != LimitingValue.POWER):
            load.set_state_and_log(f"Es kann nicht mit der vorgegebenen Stromstärke geladen werden"
                                   f"{limit.message}")

    # tested
    def filter_by_feed_in_limit(self, loads: List[Load]) -> Tuple[List[Union[Chargepoint, Load]],
                                                                  List[Union[Chargepoint, Load]]]:
        cp_with_feed_in = list(filter(lambda cp: isinstance(cp, Chargepoint)
                               and data.data.general_data.data.chargemode_config.surplus.feed_in_limit is True,
                               loads))
        cp_without_feed_in = list(filter(lambda cp: isinstance(cp, Consumer)
                                  or data.data.general_data.data.chargemode_config.surplus.feed_in_limit is False,
                                  loads))
        return cp_with_feed_in, cp_without_feed_in

    def _fix_deviating_evse_current(self, chargepoint: Chargepoint) -> float:
        """Wenn Autos nicht die volle Ladeleistung nutzen, wird unnötig eingespeist. Dann kann um den noch nicht
        genutzten Soll-Strom hochgeregelt werden. Wenn Fahrzeuge entgegen der Norm mehr Ladeleistung beziehen, als
        freigegeben, wird entsprechend weniger freigegeben, da sonst uU die untere Grenze für die Abschaltschwelle
        nicht erreicht wird.
        Wenn die Soll-Stromstärke nicht angepasst worden ist, nicht den ungenutzten EVSE-Strom aufschlagen."""
        evse_current = chargepoint.data.get.evse_current
        if evse_current is not None and chargepoint.data.set.current != chargepoint.data.set.current_prev:
            offset = evse_current - chargepoint.get_mean_current()
            offset = min(offset, MAX_EVSE_CURRENT_CHANGE)
            current_with_offset = chargepoint.data.set.current + offset
            current = min(current_with_offset, chargepoint.data.control_parameter.required_current)
            if current != chargepoint.data.set.current:
                log.debug(f"Ungenutzten Soll-Strom aufschlagen ergibt {current}A.")
            chargepoint.data.set.current = current

    def check_submode_pv_charging(self) -> None:
        evu_counter = data.data.counter_all_data.get_evu_counter()

        loads = get_loads_by_chargemodes(CONSIDERED_CHARGE_MODES_PV_ONLY)
        # Laufende Abschaltverzögerungen und Einschaltverzögerungen von oben nach unten abarbeiten (nicht mehr
        # benötigte Abschaltverzögerungen werden aufgehoben). Neue Abschaltverzögerungen von unten nach oben starten,
        # damit die niedrigste Priorität zuerst abschaltet.
        switch_off_delay = [load for load in loads
                            if load.data.control_parameter.state == ChargepointState.SWITCH_OFF_DELAY]
        switch_on_delay = [load for load in loads
                           if load.data.control_parameter.state == ChargepointState.SWITCH_ON_DELAY]
        others = [load for load in loads if load not in switch_off_delay and load not in switch_on_delay]
        for load in switch_off_delay + switch_on_delay + others[::-1]:
            try:
                def phase_switch_necessary() -> bool:
                    return isinstance(load, Chargepoint) and (load.cp_state_hw_support_phase_switch() and
                                                              load.data.get.phases_in_use != 1 and
                                                              load.data.control_parameter.template_phases == 0)
                control_parameter = load.data.control_parameter
                if load.chargemode_changed or load.submode_changed:
                    if (control_parameter.state in CHARGING_STATES):
                        if load.is_charging_stop_allowed():
                            threshold = evu_counter.calc_switch_off_threshold(load)
                            if evu_counter.calc_raw_surplus() - load.data.set.required_power < threshold:
                                control_parameter.required_currents = [0]*3
                                control_parameter.state = ChargepointState.NO_CHARGING_ALLOWED
                    else:
                        control_parameter.required_currents = [0]*3
                else:
                    if ((control_parameter.state == ChargepointState.CHARGING_ALLOWED or
                            control_parameter.state == ChargepointState.SWITCH_OFF_DELAY) and
                            phase_switch_necessary() is False):
                        evu_counter.switch_off_check_threshold(load)
                    if control_parameter.state == ChargepointState.SWITCH_OFF_DELAY:
                        evu_counter.switch_off_check_timer(load)
                    if control_parameter.state == ChargepointState.SWITCH_ON_DELAY:
                        # Wenn charge_state False und set_current > 0, will Auto nicht laden
                        evu_counter.switch_on_timer_expired(load)
                    if control_parameter.state not in CHARGING_STATES:
                        control_parameter.required_currents = [0]*3
            except Exception:
                log.exception(f"Fehler in der PV-gesteuerten Ladung bei {load.num}")

    def set_required_current_to_max(self, grouped_loads: List[Load]) -> None:
        for load in filter_loads_by_chargemodes(grouped_loads, CONSIDERED_CHARGE_MODES_SURPLUS +
                                                CONSIDERED_CHARGE_MODES_BIDI_DISCHARGE):
            try:
                control_parameter = load.data.control_parameter
                if ((isinstance(load, Chargepoint) and control_parameter.required_current != 0) or
                        (isinstance(load, Consumer) and load.data.set.switch_interval_elapsed)):
                    required_currents = control_parameter.required_currents
                    if isinstance(load, Chargepoint):
                        charging_ev_data = load.data.set.charging_ev_data

                        if load.template.data.charging_type == ChargingType.AC.value:
                            if control_parameter.phases == 1:
                                max_current = charging_ev_data.ev_template.data.max_current_single_phase
                            else:
                                max_current = charging_ev_data.ev_template.data.max_current_multi_phases
                        else:
                            max_current = charging_ev_data.ev_template.data.dc_max_current
                    elif isinstance(load, Consumer):
                        max_current = load.data.config.max_power / \
                            voltages_mean(load.data.get.voltages) / load.data.config.connected_phases

                    control_parameter.required_currents = [
                        max_current if required_currents[i] != 0 else 0 for i in range(3)]
                    control_parameter.required_current = max_current
            except Exception:
                log.exception(f"Fehler in der PV-gesteuerten Ladung bei {load.num}")


# tested
def limit_adjust_current(load: Load, new_current: float) -> float:
    if (isinstance(load, Consumer) or
            (isinstance(load, Chargepoint) and load.template.data.charging_type == ChargingType.AC.value)):
        MAX_CURRENT = 5
    else:
        MAX_CURRENT = 30
    msg = None
    if isinstance(load, Chargepoint):
        nominal_difference = load.data.set.charging_ev_data.ev_template.data.nominal_difference
    else:
        nominal_difference = 0
    if load.chargemode_changed or load.data.get.charge_state is False:
        return new_current
    else:
        # Um max. +/- 5A pro Zyklus regeln
        if (-MAX_CURRENT-nominal_difference
                < new_current - load.get_mean_current()
                < MAX_CURRENT+nominal_difference):
            current = new_current
        else:
            if new_current < load.get_mean_current():
                current = load.get_mean_current() - MAX_CURRENT

            else:
                current = load.get_mean_current() + MAX_CURRENT
        load.set_state_and_log(msg)
        return max(current,
                   load.data.control_parameter.min_current,
                   load.data.set.target_current)
