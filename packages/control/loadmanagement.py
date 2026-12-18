import logging
import operator
from typing import List, Optional, Tuple

from control import data
from control.chargepoint.chargepoint import Chargepoint
from control.counter import Counter
from control.limiting_value import LimitingValue, LoadmanagementLimit
from control.load_protocol import Load
from helpermodules.phase_handling import voltages_mean
from modules.common.utils.component_parser import get_component_name_by_id


log = logging.getLogger(__name__)


class Loadmanagement:
    def get_available_currents(self,
                               missing_currents: List[float],
                               counter: Counter,
                               load: Load,
                               feed_in: int = 0) -> Tuple[List[float], LoadmanagementLimit]:
        raw_currents_left = counter.data.set.raw_currents_left
        try:
            available_currents, limit = self._limit_by_dimming_via_direct_control(missing_currents, load)

            available_currents, new_limit = self._limit_by_dimming(available_currents, load)
            limit = new_limit if new_limit.limiting_value is not None else limit

            available_currents, new_limit = self._limit_loadmanager(available_currents, load)
            limit = new_limit if new_limit.limiting_value is not None else limit

            available_currents, new_limit = self._limit_by_ripple_control_receiver(available_currents, load)
            limit = new_limit if new_limit.limiting_value is not None else limit
        except ValueError as e:
            available_currents = [0]*3
            limit = LoadmanagementLimit(e.args[0], e)

        available_currents, new_limit = self._limit_by_current(counter, available_currents, raw_currents_left)
        limit = new_limit if new_limit.limiting_value is not None else limit

        available_currents, new_limit = self._limit_by_power(counter,
                                                             available_currents,
                                                             voltages_mean(load.data.get.voltages),
                                                             counter.data.set.raw_power_left)
        limit = new_limit if new_limit.limiting_value is not None else limit

        if f"counter{counter.num}" == data.data.counter_all_data.get_evu_counter_str():
            available_currents, new_limit = self._limit_by_unbalanced_load(
                counter, available_currents, raw_currents_left,
                len([value for value in missing_currents if value != 0]))
            limit = new_limit if new_limit.limiting_value is not None else limit
        return available_currents, limit

    def get_available_currents_surplus(self,
                                       missing_currents: List[float],
                                       load_voltage: float,
                                       counter: Counter,
                                       load: Load,
                                       feed_in: int = 0) -> Tuple[List[float], LoadmanagementLimit]:
        raw_currents_left = counter.data.set.raw_currents_left
        available_currents, limit = self._limit_by_dimming_via_direct_control(missing_currents, load)

        available_currents, new_limit = self._limit_by_ripple_control_receiver(available_currents, load)
        limit = new_limit if new_limit.limiting_value is not None else limit

        available_currents, new_limit = self._limit_by_current(counter, available_currents, raw_currents_left)
        limit = new_limit if new_limit.limiting_value is not None else limit

        surplus_config = data.data.general_data.data.chargemode_config.surplus
        feed_in_yield = surplus_config.feed_in_yield if surplus_config.feed_in_limit else None
        available_currents, new_limit = self._limit_by_power(
            counter, available_currents, load_voltage, counter.data.set.surplus_power_left, feed_in_yield)
        limit = new_limit if new_limit.limiting_value is not None else limit

        if sum(available_currents) > 0 and counter.is_intermediate_counter():
            available_currents, new_limit = self._limit_by_power(
                counter, available_currents, load_voltage, counter.data.set.raw_power_left,
                limiting_value=LimitingValue.IMPORT_POWER)
            limit = new_limit if new_limit.limiting_value is not None else limit

        if f"counter{counter.num}" == data.data.counter_all_data.get_evu_counter_str():
            available_currents, new_limit = self._limit_by_unbalanced_load(
                counter, available_currents, raw_currents_left,
                len([value for value in missing_currents if value != 0]))
            limit = new_limit if new_limit.limiting_value is not None else limit
        return available_currents, limit

    def get_available_currents_bidi(self,
                                    missing_currents: List[float],
                                    cp_voltage: float,
                                    counter: Counter,
                                    feed_in: int = 0) -> Tuple[List[float], LoadmanagementLimit]:
        raw_currents_left = counter.data.set.raw_currents_left
        available_currents, limit = self._limit_by_current(counter, missing_currents, raw_currents_left)

        available_currents, new_limit = self._limit_by_power(
            counter, available_currents, cp_voltage, counter.data.set.raw_power_left, feed_in)
        limit = new_limit if new_limit.limiting_value is not None else limit

        if f"counter{counter.num}" == data.data.counter_all_data.get_evu_counter_str():
            available_currents, new_limit = self._limit_by_unbalanced_load(
                counter, available_currents, raw_currents_left,
                len([value for value in missing_currents if value != 0]))
            limit = new_limit if new_limit.limiting_value is not None else limit

        return available_currents, limit

    def _limit_by_unbalanced_load(self,
                                  counter: Counter,
                                  available_currents: List[float],
                                  raw_currents_left: List[float],
                                  phases_to_use: int) -> Tuple[List[float], LoadmanagementLimit]:
        raw_currents_left_charging = list(map(operator.sub, raw_currents_left, available_currents))
        max_exceeding = counter.get_unbalanced_load_exceeding(raw_currents_left_charging)
        limit = LoadmanagementLimit(None, None)
        if max(max_exceeding) > 0:
            if phases_to_use < 3 and phases_to_use > 0:
                available_currents = list(map(operator.sub, available_currents, max_exceeding))
                log.debug(f"Schieflast {max_exceeding}A korrigieren: {available_currents}")
                limit = LoadmanagementLimit(
                    LimitingValue.UNBALANCED_LOAD.value.format(get_component_name_by_id(counter.num)),
                    LimitingValue.UNBALANCED_LOAD)
            elif phases_to_use == 3:
                log.debug("Schieflastkorrektur nicht möglich, da alle Phasen genutzt werden.")
        return available_currents, limit

    # tested
    def _limit_by_power(self,
                        counter: Counter,
                        available_currents: List[float],
                        cp_voltage: float,
                        raw_power_left: Optional[float],
                        feed_in: Optional[float] = None,
                        limiting_value: LimitingValue = LimitingValue.POWER) -> Tuple[List[float], LoadmanagementLimit]:
        # Mittelwert der Spannungen verwenden, um Phasenverdrehung zu kompensieren
        # (Probleme bei einphasig angeschlossenen Wallboxen)
        currents = available_currents.copy()
        limit = LoadmanagementLimit(None, None)
        raw_exported_power_left = counter.data.set.raw_exported_power_left
        total_power = sum([c * cp_voltage for c in available_currents])
        power_left = raw_power_left if total_power >= 0 else raw_exported_power_left

        if power_left is None:
            return currents, limit
        elif power_left > 0:
            if feed_in is not None:
                power_left = max(power_left - feed_in, 0)
                log.debug(f"Verbleibende Leistung unter Berücksichtigung der Einspeisegrenze: {power_left}W")
            if abs(total_power) > power_left:
                current_sum = sum(available_currents)
                for i in range(0, 3):
                    try:
                        # Am meisten belastete Phase trägt am meisten zur Leistungsreduktion bei.
                        # abs(current_sum) verhindert Vorzeichenwechsel beim Entladen.
                        currents[i] = available_currents[i] / abs(current_sum) * power_left / cp_voltage

                    except ZeroDivisionError:
                        # bei einphasig angeschlossenen Wallboxen ist die Spannung der anderen Phasen 0V
                        currents[i] = 0.0
                log.debug(f"Leistungsüberschreitung auf {power_left}W korrigieren: {available_currents}")
                limit = LoadmanagementLimit(limiting_value.value.format(get_component_name_by_id(counter.num)),
                                            limiting_value)
            return currents, limit
        else:
            return [0]*3, LoadmanagementLimit(limiting_value.value.format(get_component_name_by_id(counter.num)),
                                              limiting_value)

    # tested
    def _limit_by_current(self,
                          counter: Counter,
                          missing_currents: List[float],
                          raw_currents_left: List[float]) -> Tuple[List[float], LoadmanagementLimit]:
        available_currents = [0.0]*3
        raw_exported_currents_left = counter.data.set.raw_exported_currents_left
        limit = LoadmanagementLimit(None, None)
        for i in range(0, 3):
            if missing_currents[i] >= 0:
                available_currents[i] = min(missing_currents[i], raw_currents_left[i])
            else:
                available_currents[i] = max(missing_currents[i], -raw_exported_currents_left[i])
        if available_currents != missing_currents:
            log.debug(f"Stromüberschreitung {missing_currents}W korrigieren: {available_currents}")
            limit = LoadmanagementLimit(LimitingValue.CURRENT.value.format(get_component_name_by_id(counter.num)),
                                        LimitingValue.CURRENT)
        return available_currents, limit

    def _limit_by_dimming_via_direct_control(self,
                                             missing_currents: List[float],
                                             load: Load) -> Tuple[List[float], LoadmanagementLimit]:
        value, limit = data.data.io_actions.dimming_via_direct_control(
            {"type": "cp" if isinstance(load, Chargepoint) else "consumer", "id": load.num})
        if value is not None:
            phases = 3-missing_currents.count(0)
            current_per_phase = 4200 / 230 / phases
            available_currents = [current_per_phase -
                                  load.data.set.target_current if c > 0 else 0 for c in missing_currents]
            log.debug(f"Dimmung per Direkt-Steuerung: {available_currents}A")
        else:
            available_currents = missing_currents
        return available_currents, limit

    def _limit_by_dimming(self,
                          available_currents: List[float],
                          load: Load) -> Tuple[List[float], LoadmanagementLimit]:
        dimming_power_left, limit = data.data.io_actions.dimming_get_import_power_left(
            {"type": "cp" if isinstance(load, Chargepoint) else "consumer", "id": load.num})
        if dimming_power_left is not None:
            if sum(available_currents)*230 > dimming_power_left:
                phases = 3-available_currents.count(0)
                overload_per_phase = (sum(available_currents) - dimming_power_left/230)/phases
                available_currents = [c - overload_per_phase if c > 0 else 0 for c in available_currents]
                log.debug(f"Reduzierung der Ströme durch die Dimmung: {available_currents}A")
        return available_currents, limit

    def _limit_by_ripple_control_receiver(self,
                                          available_currents: List[float],
                                          cp: Chargepoint) -> Tuple[List[float], LoadmanagementLimit]:
        value, limit = data.data.io_actions.ripple_control_receiver({"type": "cp", "id": cp.num})
        if value != 1:
            phases = 3-available_currents.count(0)
            if phases > 1:
                max_current = cp.template.data.max_current_single_phase
            else:
                max_current = cp.template.data.max_current_multi_phases
            # target_current ist das Ergebnis der letzten Iteration. Die Differenz der begrenzten Anschlussleistung und
            # der Sollstrom der letzten Iteration dürfen daher nicht größer sein als der aktuell fehlende Strom.
            available_currents = [max(min(max_current*value - cp.data.set.target_current, c), 0)
                                  if c > 0 else 0 for c in available_currents]
            log.debug(f"Reduzierung durch RSE-Kontakt auf {value*100}%, maximal {max_current*value}A")
        return available_currents, limit

    def _limit_loadmanager(self,
                           available_currents: List[float],
                           cp: Chargepoint) -> Tuple[List[float], LoadmanagementLimit]:

        loadmanager_power_left, loadmanager_current_left, limit = data.data.io_actions.get_limit_loadmanager()

        if loadmanager_power_left is not None and loadmanager_current_left is not None:
            if sum(available_currents)*voltages_mean(cp.data.get.voltages) > loadmanager_power_left:
                phases = 3-available_currents.count(0)
                overload_per_phase = (sum(available_currents) -
                                      loadmanager_power_left/voltages_mean(cp.data.get.voltages))/phases
                available_currents = [c - overload_per_phase if c > 0 else 0 for c in available_currents]
                log.debug(
                    f"Reduzierung der Leistung auf {sum(available_currents)*voltages_mean(cp.data.get.voltages)}W "
                    f"durch den Lastmanager. (Leistungsgrenze: {loadmanager_power_left}W)")
                return available_currents, limit
            if sum(available_currents) > loadmanager_current_left:
                phases = 3 - available_currents.count(0)
                overload_per_phase = (sum(available_currents) - loadmanager_current_left) / phases
                available_currents = [max(c - overload_per_phase, 0) if c > 0 else 0 for c in available_currents]
                log.debug(
                    f"Reduzierung der Ströme auf {available_currents}A durch den Lastmanager. "
                    f"(Stromgrenze: {loadmanager_current_left}A)")
                return available_currents, limit
        return available_currents, limit
