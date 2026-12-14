""" Starten des Lade-Vorgangs
"""
import logging
from threading import Thread
from typing import List, Optional

from control.bat_all import get_bat_components_by_controllability
from control.chargelog import chargelog
from control.chargepoint import chargepoint
from control import data
from control.chargepoint.chargepoint_state import CHARGING_STATES, ChargepointState
from control.consumer.consumer import Consumer
from control.consumer.usage import ConsumerUsage
from control.io_device import IoOutputRequests
from helpermodules import timecheck
from helpermodules.phase_handling import voltages_mean
from helpermodules.utils._thread_handler import joined_thread_handler
from modules.common.abstract_consumer import CurrentValues
from modules.common.abstract_io import AbstractIoDevice
from modules.common.configurable_consumer import SetLimitData
from modules.common.configurable_device import set_power_limit_wrapper
from modules.common.fault_state import FaultStateContext
from modules.common.fault_state_level import FaultStateLevel
from modules.io_actions.controllable_consumers.dimming.api_io import DimmingIo
from modules.io_actions.controllable_consumers.dimming_direct_control.api import DimmingDirectControl
from modules.io_actions.generator_systems.stepwise_control.api_eebus import StepwiseControlEebus
from modules.io_actions.generator_systems.stepwise_control.api_io import StepwiseControlIo
from dataclasses import replace

log = logging.getLogger(__name__)
control_command_log = logging.getLogger("steuve_control_command")


class Process:
    def __init__(self) -> None:
        pass

    def _prepend_state_message(self, prefix: str, state_str: Optional[str]) -> str:
        suffix = state_str or ""
        return f"{prefix} {suffix}".strip()

    def process_algorithm_results(self) -> None:
        try:
            modules_threads: List[Thread] = []
            log.info("# Ladung starten.")
            for cp in data.data.cp_data.values():
                try:
                    control_parameter = cp.data.control_parameter
                    if control_parameter.state != ChargepointState.NO_CHARGING_ALLOWED or cp.data.set.current != 0:
                        # Ladelog-Daten müssen vor dem Setzen des Stroms gesammelt werden,
                        # damit bei Phasenumschaltungs-empfindlichen EV sicher noch nicht geladen wurde.
                        chargelog.collect_data(cp)
                        cp.initiate_control_pilot_interruption()
                        cp.initiate_phase_switch()
                        if control_parameter.state == ChargepointState.NO_CHARGING_ALLOWED and cp.data.set.current != 0:
                            control_parameter.state = ChargepointState.WAIT_FOR_USING_PHASES
                        cp.set_timestamp_charge_start()
                        self._update_state_cp(cp)
                    else:
                        control_parameter.state = ChargepointState.NO_CHARGING_ALLOWED
                        cp.data.set.current = 0
                        cp.set_timestamp_charge_start()

                    if cp.data.get.charge_state:
                        cp.data.get.state_str = self._prepend_state_message("Fahrzeug lädt.", cp.data.get.state_str)
                    elif cp.data.set.current != 0:
                        cp.data.get.state_str = self._prepend_state_message(
                            "Strom freigegeben, warten auf Fahrzeug.", cp.data.get.state_str)
                    if cp.chargepoint_module.fault_state.fault_state != FaultStateLevel.NO_ERROR:
                        cp.chargepoint_module.fault_state.store_error()
                    modules_threads.append(self._start_charging(cp))
                    cp.remember_previous_values()
                except Exception:
                    log.exception("Fehler im Process-Modul für Ladepunkt "+str(cp))
            if data.data.bat_all_data.data.set.set_limit:
                for bat_component in get_bat_components_by_controllability()[0]:
                    setpoint = replace(
                        data.data.bat_data[f"bat{bat_component.component_config.id}"].data.set
                    )
                    modules_threads.append(
                        Thread(
                            target=set_power_limit_wrapper,
                            args=(bat_component,
                                  setpoint),
                            name=f"set power limit {bat_component.component_config.id}"))
            io_output_requests = IoOutputRequests()
            for consumer in data.data.consumer_data.values():
                try:
                    self._update_state_consumer(consumer)
                    if consumer.data.get.state_str is None:
                        if consumer.data.usage.type == ConsumerUsage.METER_ONLY:
                            consumer.data.get.state_str = "Messwerte des Verbrauchers werden erfasst."
                        elif consumer.data.usage.type == ConsumerUsage.SELF_CONTROLLED:
                            consumer.data.get.state_str = "Messwerte werden an den Verbraucher übermittelt."
                    if consumer.data.get.charge_state:
                        consumer.data.get.state_str = self._prepend_state_message(
                            "Verbraucher läuft.", consumer.data.get.state_str)
                    elif consumer.data.set.current != 0:
                        consumer.data.get.state_str = self._prepend_state_message(
                            "Strom freigegeben, warten auf Verbraucher.", consumer.data.get.state_str)

                    consumer.set_plug_state()
                    consumer_thread = self._start_consumer(consumer, io_output_requests)
                    if consumer_thread is not None:
                        modules_threads.append(consumer_thread)
                except Exception:
                    log.exception("Fehler im Process-Modul für Verbaucher "+str(consumer))
            for action, io_device in data.data.io_actions.iter_actions_with_io_device():
                with FaultStateContext(io_device.fault_state, update_always=False):
                    try:
                        if isinstance(action, DimmingDirectControl):
                            for d in action.config.configuration.devices:
                                if d["type"] == "io":
                                    # active output (True) if no dimming
                                    io_output_requests.set_digital(
                                        d["id"], d["digital_output"], action.dimming_via_direct_control()[0] is None)
                        if isinstance(action, DimmingIo):
                            for d in action.config.configuration.devices:
                                if d["type"] == "io":
                                    # active output (True) if no dimming
                                    io_output_requests.set_digital(
                                        d["id"], d["digital_output"], not action.dimming_active())
                        if isinstance(action, (StepwiseControlEebus, StepwiseControlIo)):
                            # check if passthrough is enabled
                            if (action.config.configuration.passthrough_enabled and
                                    action.config.configuration.io_output_device is not None):
                                # find output pattern by value
                                for pattern in action.config.configuration.output_pattern:
                                    if pattern["value"] == action.control_stepwise()[0]:
                                        # set digital outputs according to matching output_pattern
                                        output_id = action.config.configuration.io_output_device
                                        if data.data.io_states[f"io_states{output_id}"].data.set.digital_output is None:
                                            raise ValueError(
                                                f"Ausgänge des I/O-Geräts {output_id} sind nicht verfügbar. "
                                                "Bitte Verbindung und Konfiguration prüfen.")
                                        for output, value in pattern["matrix"].items():
                                            io_output_requests.set_digital(output_id, output, value)
                    except KeyError as e:
                        control_command_log.error(
                            f"Ausgang konnte für die Aktion {action.config.name} nicht zugeordnet werden.")
                        raise KeyError(f"Ausgang konnte für die Aktion {action.config.name} nicht zugeordnet werden. "
                                       "Bitte prüfen Sie die Konfiguration.") from e
            for io in data.data.system_data.values():
                if isinstance(io, AbstractIoDevice):
                    analog_output, digital_output = io_output_requests.get(io.config.id)
                    modules_threads.append(
                        Thread(
                            target=io.write,
                            args=(analog_output, digital_output),
                            name=f"set output io{io.config.id}"))
            if modules_threads:
                joined_thread_handler(modules_threads, 3)
        except Exception:
            log.exception("Fehler im Process-Modul")

    def _update_state_cp(self, chargepoint: chargepoint.Chargepoint) -> None:
        """aktualisiert den Zustand des Ladepunkts.
        """
        charging_ev = chargepoint.data.set.charging_ev_data

        current = round(chargepoint.data.set.current, 2)
        # Zur Sicherheit - nach dem der Algorithmus abgeschlossen ist - nochmal die Einhaltung der Stromstärken
        # prüfen.
        current = chargepoint.check_min_max_current(current, chargepoint.data.control_parameter.phases)

        # Wenn bei einem EV, das keine Umschaltung verträgt, vor dem ersten Laden noch umgeschaltet wird, darf kein
        # Strom gesetzt werden.
        if (charging_ev.ev_template.data.prevent_phase_switch and
                chargepoint.data.set.log.imported_since_plugged == 0 and
                chargepoint.data.control_parameter.state == ChargepointState.PERFORMING_PHASE_SWITCH):
            current = 0

        # Unstimmige Werte loggen
        if (chargepoint.data.control_parameter.state == ChargepointState.SWITCH_ON_DELAY and
                data.data.counter_all_data.get_evu_counter().data.set.reserved_surplus == 0):
            log.error("Reservierte Leistung kann am Algorithmus-Ende nicht 0 sein.")
        if (chargepoint.data.set.charging_ev_data.ev_template.data.prevent_phase_switch and
                chargepoint.data.get.charge_state and
                chargepoint.data.set.current == 0):
            log.error(
                "LP"+str(chargepoint.num)+": Ladung wurde trotz verhinderter Unterbrechung gestoppt.")

        # Wenn ein EV zugeordnet ist und die Phasenumschaltung aktiv ist, darf kein Strom gesetzt werden.
        if chargepoint.data.control_parameter.state == ChargepointState.PERFORMING_PHASE_SWITCH:
            current = 0

        chargepoint.data.set.current = current
        if chargepoint.data.get.plug_state:
            log.info(f"LP{chargepoint.num}: set current {current} A, "
                     f"state {ChargepointState(chargepoint.data.control_parameter.state).name}")

    def _start_charging(self, chargepoint: chargepoint.Chargepoint) -> Thread:
        return Thread(target=chargepoint.chargepoint_module.set_current,
                      args=(chargepoint.data.set.current,),
                      name=f"set current cp{chargepoint.chargepoint_module.config.id}")

    def _update_state_consumer(self, consumer: Consumer) -> None:
        control_parameter = consumer.data.control_parameter

        if consumer.data.set.switch_interval_elapsed is False:
            log.debug("Intervall für neuen Schaltbefehl nicht abgelaufen.")
            consumer.data.set.current = consumer.data.set.current_prev
        else:
            consumer.data.set.current = round(consumer.data.set.current, 2)
        if consumer.data.set.current != consumer.data.set.current_prev:
            consumer.data.set.timestamp_last_current_set = timecheck.create_timestamp()
        if consumer.data.set.current != 0 and control_parameter.state not in CHARGING_STATES:
            control_parameter.state = ChargepointState.CHARGING_ALLOWED
        if control_parameter.state != ChargepointState.NO_CHARGING_ALLOWED or consumer.data.set.current != 0:
            consumer.set_timestamp_charge_start()
        consumer.data.set.power = consumer.data.set.current * \
            voltages_mean(consumer.data.get.voltages) * consumer.data.config.connected_phases
        log.info(f"Verbraucher{consumer.num}: set current {consumer.data.set.current} A, "
                 f"state {ChargepointState(control_parameter.state).name}")

    def _start_consumer(self, consumer: Consumer, io_output_requests: IoOutputRequests) -> Optional[Thread]:
        if consumer.data.usage.type == ConsumerUsage.METER_ONLY:
            return None
        elif consumer.data.usage.type in (ConsumerUsage.CONTINUOUS,
                                          ConsumerUsage.SUSPENDABLE_ONOFF):
            switch = consumer.module.switch_on if consumer.data.set.current > 0 else consumer.module.switch_off
            if consumer.module.sets_io_outputs:
                # nur Berechnung, daher synchron: Die Werte müssen feststehen, bevor die I/O-Geräte schreiben
                switch(io_output_requests)
                return None
            return Thread(target=switch, name=f"set state consumer{consumer.num}")
        elif consumer.data.usage.type == ConsumerUsage.SELF_CONTROLLED:
            current_values = CurrentValues(
                bat_power=data.data.bat_all_data.data.get.power,
                bat_soc=data.data.bat_all_data.data.get.soc,
                cp_power=data.data.cp_all_data.data.get.power,
                evu_power=data.data.counter_all_data.get_evu_counter().data.get.power,
                home_consumption=(data.data.counter_all_data.data.set.home_consumption +
                                  data.data.counter_all_data.data.set.not_in_home_consumption),
                pv_power=data.data.pv_all_data.data.get.power
            )
            return Thread(target=consumer.module.send_values,
                          args=(current_values,),
                          name=f"send values consumer{consumer.num}")
        elif consumer.data.usage.type == ConsumerUsage.SUSPENDABLE_TUNABLE:
            set_limit_data = SetLimitData(max_power=consumer.data.config.max_power,
                                          io_output_requests=io_output_requests)
            if consumer.module.sets_io_outputs:
                # nur Berechnung, daher synchron: Die Werte müssen feststehen, bevor die I/O-Geräte schreiben
                consumer.module.set_power_limit(consumer.data.set.power, set_limit_data)
                return None
            return Thread(target=consumer.module.set_power_limit,
                          args=(consumer.data.set.power, set_limit_data),
                          name=f"set power consumer{consumer.num}")
        else:
            log.error(f"Verbraucher{consumer.num}: Unbekannter usage.type {consumer.data.usage.type}")
            return None
