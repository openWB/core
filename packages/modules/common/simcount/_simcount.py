""" Sim Count
Berechnet die importierte und exportierte Leistung, wenn der Zähler / PV-Modul / Speicher diese nicht liefert.
"""
import logging
import math
import time
from typing import Optional

from control import data as data_module
from modules.common.component_type import ComponentType
from modules.common.simcount._calculate import calculate_import_export
from modules.common.simcount.simcounter_state import SimCounterState
from modules.common.simcount._simcounter_store import SimCounterStoreBroker, restore_last_energy

log = logging.getLogger(__name__)


def sim_count(power_present: float,
              topic: str = "",
              previous_state: SimCounterState = None,
              component_type: Optional[ComponentType] = None) -> SimCounterState:
    """ emulate import export

    Parameters
    ----------
    power_present: aktuelle Leistung
    topic: Topic, für den Broker
    data: bisheriger state
    prefix: prefix für die ramdisk-Datei

    Return
    ------
    neuer state
    """
    store = SimCounterStoreBroker()
    timestamp_present = time.time()

    if math.isnan(power_present):
        raise ValueError("power_present is NaN.")

    if isinstance(power_present, (int, float)):
        if previous_state is None:
            log.debug("No previous state found. Starting new simulation.")
            return store.initialize(component_type, topic, power_present, timestamp_present)
        else:
            log.debug("Previous state: %s", previous_state)
            if math.isnan(previous_state.imported):
                log.error("imported is NaN. Reset simcount state.")
                previous_state.imported = restore_last_energy(topic, "imported", component_type)
            if math.isnan(previous_state.exported):
                log.error("exported is NaN. Reset simcount state.")
                previous_state.exported = restore_last_energy(topic, "exported", component_type)
            elapsed = timestamp_present - previous_state.timestamp
            control_interval = data_module.data.general_data.data.control_interval
            if elapsed <= 0:
                # The retained timestamp may be ahead of the system clock after a restart.
                # Start a new interval without assigning energy to either direction.
                log.warning("Non-increasing simcount timestamp. Keeping previous energy totals.")
                imported, exported = 0, 0
            else:
                if elapsed > 2 * control_interval:
                    log.warning("Time difference between previous state and current state is too large. "
                                "Set time difference to control interval.")
                    elapsed = control_interval
                imported, exported = calculate_import_export(elapsed / 3600, previous_state.power, power_present)
            if math.isnan(imported) or math.isnan(exported):
                raise ValueError("imported or exported is NaN. Retain previous state.")
            current_state = SimCounterState(
                timestamp_present,
                power_present,
                previous_state.imported + imported,
                previous_state.exported + exported
            )
            log.debug("imported: %g Wh, exported: %g Wh, new state: %s", imported, exported, current_state)
            store.save(topic, current_state)
            return current_state
