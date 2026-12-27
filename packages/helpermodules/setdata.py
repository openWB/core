""" Modul, um die Daten vom Broker zu erhalten.
"""

import copy
from pathlib import Path
from threading import Event
from typing import List, Optional, Tuple, Any
import re
import paho.mqtt.client as mqtt
from paho.mqtt.properties import Properties
from paho.mqtt.reasoncodes import ReasonCode

import logging
from control import data
from control.chargepoint.chargepoint_data import normalize_ocpp_connector_values
from helpermodules import hardware_configuration, subdata
from helpermodules.broker import BrokerClient
from helpermodules.filesystem_migrations import FilesystemMigrations
from helpermodules.pub import Pub
from helpermodules.utils.topic_parser import decode_payload, get_index, get_index_position
from helpermodules.update_config import UpdateConfig
import dataclass_utils

log = logging.getLogger(__name__)
mqtt_log = logging.getLogger("mqtt")

TIMESTAMP_2100 = 4102441200  # 01.01.2100 00:00:00


class SetData:
    def __init__(self,
                 event_ev_template: Event,
                 event_cp_config: Event,
                 event_soc: Event,
                 event_subdata_initialized: Event):
        self.event_ev_template = event_ev_template
        self.event_cp_config = event_cp_config
        self.event_soc = event_soc
        self.event_subdata_initialized = event_subdata_initialized
        self.heartbeat = False

    def set_data(self):
        self.internal_broker_client = BrokerClient("mqttset", self.on_connect, self.on_message)
        self.event_subdata_initialized.wait()
        log.debug("Subdata initialization completed. Starting setdata loop to broker.")
        self.internal_broker_client.start_infinite_loop()

    def disconnect(self) -> None:
        self.internal_broker_client.disconnect()

    def on_connect(self,
                   client: mqtt.Client,
                   userdata: Any,
                   flags: mqtt.ConnectFlags,
                   reason_code: ReasonCode,
                   properties: Optional[Properties]) -> None:
        """ connect to broker and subscribe to set topics
        """
        client.subscribe("openWB/set/#", 2)

    def on_message(self, client: mqtt.Client, userdata, msg: mqtt.MQTTMessage):
        """ ruft die Funktion auf, um das Topic zu verarbeiten. Wenn die Topics mit Locking verarbeitet werden,
        wird gewartet, bis das Locking aufgehoben wird.

        Parameters
        ----------
        client : (unused)
            vorgegebener Parameter
        userdata : (unused)
            vorgegebener Parameter
        msg:
            enthält Topic und Payload
        """
        self.heartbeat = True
        if decode_payload(msg.payload) != "":
            mqtt_log.debug(f"Topic: {msg.topic}, Payload: {decode_payload(msg.payload)}")
            if "openWB/set/vehicle/" in msg.topic:
                if "openWB/set/vehicle/template/ev_template/" in msg.topic:
                    self.event_ev_template.wait(5)
                    self.process_vehicle_ev_template_topic(msg)
                elif "openWB/set/vehicle/template/charge_template/" in msg.topic:
                    self.process_vehicle_charge_template_topic(msg)
                else:
                    self.process_vehicle_topic(msg)
            elif "openWB/set/chargepoint/" in msg.topic:
                if "openWB/set/chargepoint/" in msg.topic and "/set/charge_template" in msg.topic:
                    self.process_vehicle_charge_template_topic(msg)
                else:
                    self.process_chargepoint_topic(msg)
            elif "openWB/set/pv/" in msg.topic:
                self.process_pv_topic(msg)
            elif "openWB/set/bat/" in msg.topic:
                self.process_bat_topic(msg)
            elif "openWB/set/general/" in msg.topic:
                self.process_general_topic(msg)
            elif ("openWB/set/io/" in msg.topic or "openWB/set/internal_io/" in msg.topic):
                self.process_io_topic(msg)
            elif "openWB/set/mqtt/" in msg.topic:
                self.process_mqtt_topic(msg)
            elif "openWB/set/optional/" in msg.topic:
                self.process_optional_topic(msg)
            elif "openWB/set/counter/" in msg.topic:
                self.process_counter_topic(msg)
            elif "openWB/set/log/" in msg.topic:
                self.process_log_topic(msg)
            elif "openWB/set/graph/" in msg.topic:
                self.process_graph_topic(msg)
            elif "openWB/set/system/" in msg.topic:
                self.process_system_topic(msg)
            elif "openWB/set/command/" in msg.topic:
                self.process_command_topic(msg)
            elif "openWB/set/internal_chargepoint/" in msg.topic:
                self.process_internal_chargepoint_topic(msg)
            elif "openWB/set/internal_socket/" in msg.topic:
                self.process_wallbox_socket_topic(msg)
            elif "openWB/set/LegacySmartHome/" in msg.topic:
                self.process_legacy_smart_home_topic(msg)
            elif "openWB/set/consumer/" in msg.topic:
                self.process_consumer_topic(msg)

    def _validate_value(self, msg: mqtt.MQTTMessage, data_type, ranges=[], collection=None, pub_json=False,
                        retain: bool = True):
        """ prüft, ob der Wert vom angegebenen Typ ist.

        Parameter
        ---------
        msg:
            Broker-Nachricht
        data_type: float, int, str, "json", None, bool
            Datentyp (None für komplexe Datenstrukturen, wie z.B. Hierarchie)
        ranges: [(int/float/None, int/float/None), ..]
            Liste mit Tuples, die die Wertebereiche enthalten (None für unendlich)
        collection = list/dict
            Angabe, ob und welche Kollektion erwartet wird
        pub_json : true/false
            gibt an, ob das Topic von openWB/set/.. an openWB/.. veröffentlicht werden soll oder ein json-Objekt,
            dass mehrere Daten enthält.
        """
        valid = False
        try:
            value = decode_payload(msg.payload)
            if data_type is None or data_type == "json":
                # Wenn kein gültiges json-Objekt übergeben worden wäre, wäre bei loads eine Exception aufgetreten.
                valid = True
            elif collection is not None:
                if self._validate_collection_value(msg, data_type, ranges, collection):
                    valid = True
            elif data_type == str:
                if isinstance(value, str) or isinstance(value, type(None)):
                    valid = True
                else:
                    log.error(f"Payload ungültig: Topic {msg.topic}, Payload {value} sollte ein String sein.")
            elif isinstance(data_type, Tuple):
                if int in data_type:
                    if self._validate_min_max_value(value, msg, int, ranges):
                        valid = True
                if float in data_type:
                    if self._validate_min_max_value(value, msg, float, ranges):
                        valid = True
                if None in data_type and isinstance(value, type(None)):
                    valid = True
            elif data_type == int or data_type == float:
                if isinstance(value, type(None)) or self._validate_min_max_value(value, msg, data_type, ranges):
                    valid = True
            elif data_type == bool:
                valid, value = self._validate_bool_value(value, msg)

            if valid:
                if not pub_json:
                    Pub().pub(msg.topic.replace('set/', '', 1), value, retain=retain)
                    Pub().pub(msg.topic, "")
                else:
                    # aktuelles json-Objekt liegt in subdata
                    index = get_index(msg.topic)
                    if "ev_template" in msg.topic:
                        event = self.event_ev_template
                        if "et"+str(index) in subdata.SubData.ev_template_data:
                            template = copy.deepcopy(
                                subdata.SubData.ev_template_data["et"+str(index)].data)
                        else:
                            template = {}
                    elif re.search("^openWB/set/chargepoint/[1-9][0-9]*/config.*$", msg.topic) is not None:
                        event = self.event_cp_config
                        if "cp"+str(index) in subdata.SubData.cp_data:
                            template = dataclass_utils.asdict(
                                subdata.SubData.cp_data["cp"+str(index)].chargepoint.data.config)
                        else:
                            template = {}
                    elif "soc_module/calculated_soc_state/manual_soc" in msg.topic:
                        event = self.event_soc
                        if "ev"+str(index) in subdata.SubData.ev_data:
                            template = dataclass_utils.asdict(
                                subdata.SubData.ev_data["ev"+str(index)].soc_module.calculated_soc_state)
                        else:
                            template = {}
                    else:
                        raise ValueError("Zu "+msg.topic+" konnte kein passendes json-Objekt gefunden werden.")
                    # Wert, der aktualisiert werden soll, erstellen/finden und updaten
                    if event == self.event_cp_config:
                        key_list = msg.topic.split("/")[5:]
                    else:
                        key_list = msg.topic.split("/")[6:]
                    self._change_key(template, key_list, value)
                    # publish
                    index_pos = get_index_position(msg.topic)
                    if event == self.event_cp_config:
                        topic = msg.topic[:index_pos]+"/config"
                    elif event == self.event_soc:
                        topic = msg.topic[:index_pos]+"/soc_module/calculated_soc_state"
                    else:
                        topic = msg.topic[:index_pos]
                    topic = topic.replace('set/', '', 1)
                    Pub().pub(topic, template, retain=retain)
                    Pub().pub(msg.topic, "")
                    event.clear()
            else:
                Pub().pub(msg.topic, "")
        except Exception:
            log.exception(f"Fehler im setdata-Modul: Topic {msg.topic}, Value: {msg.payload}")
            Pub().pub(msg.topic, "")

    def _change_key(self, next_level, key_list, value):
        """ rekursive Funktion, die den Eintrag im entsprechenden Dictionary aktualisiert oder anlegt.

        Parameter
        ---------
        next_level: dict
            Beim ersten Aufruf: Dictionary, das aktualisiert werden soll.
            Danach: Dictionary aus den verschachtelten Dictionaries, das gerade betrachtet werden soll.
        key_list: list
            Liste der Keys aus den verschachtelten Dictionaries, unter denen der Eintrag zu finden ist.
        value:
            Wert, der geschrieben werden soll.
        """
        if len(key_list) == 1:
            next_level[key_list[0]] = value
        else:
            if key_list[0] not in next_level:
                next_level[key_list[0]] = {}
            next_key = key_list[0]
            key_list.pop(0)
            self._change_key(next_level[next_key], key_list, value)

    def _validate_collection_value(self, msg: mqtt.MQTTMessage, data_type, ranges=None, collection=None):
        """ prüft, ob die Liste vom angegebenen Typ ist und ob Minimal- und Maximalwert eingehalten werden.

        Parameter
        ---------
        msg:
            Broker-Nachricht
        data_type: float, int
            Datentyp, den die Liste enthalten soll
        ranges: tuple, optional
            (min_value, max_value), die die Minimal- und Maximalwerte angeben
        collection: type, optional
            Angabe, ob und welche Kollektion erwartet wird (list oder dict)
        """
        try:
            valid = False
            value = decode_payload(msg.payload)
            if collection is not None and isinstance(value, collection):
                if isinstance(value, list):
                    if ranges is not None:
                        valid = all(self._validate_min_max_value(item, msg, data_type, ranges) for item in value)
                    else:
                        valid = all(isinstance(item, data_type) for item in value)
                elif isinstance(value, dict):
                    if ranges is not None:
                        valid = all(
                            self._validate_min_max_value(item, msg, data_type, ranges) for item in value.values())
                    else:
                        valid = all(isinstance(item, data_type) for item in value.values())
            if not valid:
                log.error(f"Payload ungültig: Topic '{msg.topic}', Payload '{value}' "
                          f"sollte eine Kollektion vom Typ {collection} sein "
                          f"und nur Elemente vom Typ {data_type} enthalten.")
            return valid
        except Exception:
            log.exception(f"Fehler im setdata-Modul: Topic {msg.topic}, Value: {msg.payload}")

    def _validate_min_max_value(self, value, msg: mqtt.MQTTMessage, data_type,
                                ranges: Optional[List[Tuple[int, float]]] = None):
        """ prüft, ob der Payload Minimal- und Maximalwert einhält.

        Parameter
        ---------
        value: int/float
            dekodierter Payload
        msg:
            Broker-Nachricht
        data_type: float, int
            Datentyp
        min_value: int/float
            Minimalwert
        max_value= int/float
            Maximalwert
        """
        try:
            valid = True
            # Wenn ein Float erwartet wird, kann auch ein Int akzeptiert werden, da dies automatisch umgewandelt
            # wird, falls erforderlich.
            if isinstance(value, data_type) or (data_type == float and isinstance(value, int)):
                if ranges:
                    for range in ranges:
                        if range[0] is not None and range[1] is not None:
                            if range[0] <= value <= range[1]:
                                break
                        elif range[0] is not None:
                            if value >= range[0]:
                                break
                        elif range[1] is not None:
                            if value <= range[1]:
                                break
                    else:
                        log.error("Payload ungültig: Topic "+str(msg.topic)+", Payload " +
                                  str(value)+" liegt in keinem der angegebenen Wertebereiche.")
                        valid = False
            elif value is None:
                if ranges:
                    for range in ranges:
                        if range[0] is None and range[1] is None:
                            break
                    else:
                        log.error("Payload ungültig: Topic "+str(msg.topic) +
                                  ", Payload "+str(value)+" darf nicht 'None' sein.")
                        valid = False
                else:
                    log.error("Payload ungültig: Topic "+str(msg.topic) +
                              ", Payload "+str(value)+" darf nicht 'None' sein.")
                    valid = False
            else:
                if data_type == int:
                    log.error("Payload ungültig: Topic "+str(msg.topic) +
                              ", Payload "+str(value)+" sollte ein Int sein.")
                elif data_type == float:
                    log.error("Payload ungültig: Topic "+str(msg.topic) +
                              ", Payload "+str(value)+" sollte ein Float sein.")
                valid = False
            return valid
        except Exception:
            log.exception(f"Fehler im setdata-Modul: Topic {msg.topic}, Value: {msg.payload}")

    def _validate_bool_value(self, value, msg: mqtt.MQTTMessage):
        if isinstance(value, bool):
            return True, value
        else:
            if value == 0 or value == 1:
                return True, bool(value)
            else:
                log.error(f"Payload ungültig: Topic {msg.topic}, Payload {value} sollte ein Boolean oder 0/1 sein.")
                return False, value

    def __unknown_topic(self, msg: mqtt.MQTTMessage) -> None:
        try:
            if msg.payload:
                log.error(f"Unbekanntes set-Topic: {msg.topic}, {decode_payload(msg.payload)}")
                Pub().pub(msg.topic, "")
            else:
                log.error("Unbekanntes set-Topic: " +
                          str(msg.topic)+" mit leerem Payload")
                Pub().pub(msg.topic, "")
        except Exception:
            log.exception(f"Fehler im setdata-Modul: Topic {msg.topic}, Value: {msg.payload}")

    def __unknown_id(self, msg: mqtt.MQTTMessage) -> None:
        log.warning(f"Keine ID {get_index(msg.topic)} mit gültiger Konfiguration für Topic {msg.topic} mit "
                    f"Payload {decode_payload(msg.payload)} gefunden.")

    def process_vehicle_topic(self, msg: mqtt.MQTTMessage):
        """ Handler für die EV-Topics

         Parameters
        ----------
        msg:
            enthält Topic und Payload
        """
        try:
            if "/name" in msg.topic:
                self._validate_value(msg, str)
            elif "/color" in msg.topic:
                self._validate_value(msg, str)
            elif "/info" in msg.topic:
                self._validate_value(msg, "json")
            elif "openWB/set/vehicle/set/vehicle_update_completed" in msg.topic:
                self._validate_value(msg, bool)
            elif "/set/soc_error_counter" in msg.topic:
                self._validate_value(msg, int, [(0, float("inf"))])
            elif "/soc_module/calculated_soc_state/manual_soc" in msg.topic:
                self._validate_value(msg, float, [(0, 100)], pub_json=True)
            elif ("/soc_module/calculated_soc_state" in msg.topic or
                  "/soc_module/config" in msg.topic or
                  "/soc_module/general_config" in msg.topic):
                self._validate_value(msg, "json")
            elif "/get/fault_state" in msg.topic:
                self._validate_value(msg, int, [(0, 2)])
            elif "/get/fault_str" in msg.topic:
                self._validate_value(msg, str)
            elif "/tag_id" in msg.topic:
                self._validate_value(msg, str, collection=list)
            elif msg.topic.endswith("/charge_without_ocpp"):
                self._validate_value(msg, bool)
            elif ("/charge_template" in msg.topic or
                    "/ev_template" in msg.topic):
                self._validate_value(msg, int, [(0, float("inf"))])
            elif ("/get/soc_request_timestamp" in msg.topic or
                  "/get/soc_timestamp" in msg.topic):
                self._validate_value(msg, float, [(0, TIMESTAMP_2100)])
            elif "/get/soc" in msg.topic:
                self._validate_value(msg, float, [(0, 100)])
            elif "/get/range" in msg.topic:
                self._validate_value(msg, float, [(0, 1000)])
            elif "/get/odometer" in msg.topic:
                self._validate_value(msg, float, [(0, 9999999)])
            elif "/get/force_soc_update" in msg.topic:
                self._validate_value(msg, bool)
            else:
                self.__unknown_topic(msg)
        except Exception:
            log.exception(f"Fehler im setdata-Modul: Topic {msg.topic}, Value: {msg.payload}")

    def process_vehicle_charge_template_topic(self, msg: mqtt.MQTTMessage):
        """ Handler für die Lade-Profil-Topics
        Parameters
        ----------
        msg:
            enthält Topic und Payload
        """
        try:
            if (re.search("/vehicle/template/charge_template/[0-9]+$", msg.topic) is not None or
                    re.search("/chargepoint/[0-9]+/set/charge_template$", msg.topic) is not None):
                self._validate_value(msg, "json")
                if data.data.general_data.data.temporary_charge_templates_active is False:
                    if re.search("/chargepoint/[0-9]+/set/charge_template$", msg.topic) is not None:
                        payload = decode_payload(msg.payload)
                        Pub().pub(f"openWB/vehicle/template/charge_template/{payload['id']}", payload)
                        cp_num = get_index(msg.topic)
                    else:
                        cp_num = None
                    template_id = int(decode_payload(msg.payload)["id"])
                    for vehicle in data.data.ev_data.values():
                        if vehicle.data.charge_template == template_id:
                            for cp in data.data.cp_data.values():
                                if cp.num == cp_num:
                                    # nicht an den Ladepunkt senden, der das Topic gesendet hat
                                    continue
                                if cp.data.config.ev == vehicle.num:
                                    if decode_payload(msg.payload) == "":
                                        Pub().pub(
                                            f"openWB/chargepoint/{cp.num}/set/charge_template", "")
                                    else:
                                        Pub().pub(
                                            f"openWB/chargepoint/{cp.num}/set/charge_template",
                                            decode_payload(msg.payload))
            else:
                self.__unknown_topic(msg)
        except Exception:
            log.exception(f"Fehler im setdata-Modul: Topic {msg.topic}, Value: {msg.payload}")

    def process_vehicle_ev_template_topic(self, msg: mqtt.MQTTMessage):
        try:
            if "ev_template" in msg.topic:
                self._validate_value(msg, "json")
            else:
                self.__unknown_topic(msg)
        except Exception:
            log.exception(f"Fehler im setdata-Modul: Topic {msg.topic}, Value: {msg.payload}")

    def process_chargepoint_topic(self, msg: mqtt.MQTTMessage):
        """ Handler für die Ladepunkt-Topics

         Parameters
        ----------

        msg:
            enthält Topic und Payload
        """
        try:
            if ("openWB/set/chargepoint/get/imported" in msg.topic or
                    "openWB/set/chargepoint/get/exported" in msg.topic or
                    "openWB/set/chargepoint/get/power" in msg.topic or
                    "openWB/set/chargepoint/get/daily_imported" in msg.topic or
                    "openWB/set/chargepoint/get/daily_exported" in msg.topic):
                self._validate_value(msg, float)
            elif re.search("chargepoint/[0-9]+/config/template$", msg.topic) is not None:
                self._validate_value(msg, int, pub_json=True)
            elif "openWB/set/chargepoint/get/fault_state" in msg.topic:
                self._validate_value(msg, int, [(0, 2)])
            elif "openWB/set/chargepoint/get/fault_str" in msg.topic:
                self._validate_value(msg, str)
            elif "template" in msg.topic:
                self._validate_value(msg, "json")
            elif re.search("chargepoint/[0-9]+/config$", msg.topic) is not None:
                self._validate_value(msg, "json")
            elif subdata.SubData.cp_data.get(f"cp{get_index(msg.topic)}"):
                if ("/set/current" in msg.topic or
                        "/set/current_prev" in msg.topic):
                    if hardware_configuration.get_hardware_configuration_setting("dc_charging"):
                        self._validate_value(msg, float, [(float("-inf"), 0), (0, 0), (6, 32), (0, 450)])
                    else:
                        self._validate_value(msg, float, [(float("-inf"), 0), (6, 32), (0, 0)])
                elif "/set/required_power" in msg.topic:
                    # Don't accept NaN
                    self._validate_value(msg, float, [(float("-inf"), float("inf"))])
                elif "/set/phases_to_use" in msg.topic:
                    self._validate_value(msg, int, [(0, 3)])
                elif ("/set/manual_lock" in msg.topic or
                        "/set/perform_control_pilot_interruption" in msg.topic or
                        "/set/perform_phase_switch" in msg.topic or
                        "/set/ocpp_transaction_active" in msg.topic or
                        "/set/charge_state_prev" in msg.topic or
                        "/set/plug_state_prev" in msg.topic):
                    self._validate_value(msg, bool)
                elif "/set/state_prev" in msg.topic:
                    self._validate_value(msg, int, [(0, 7)])
                elif "/set/autolock_state" in msg.topic:
                    self._validate_value(msg, int, [(0, 4)])
                elif msg.topic.endswith(("/set/rfid_timestamp", "/set/ocpp_rfid_since")):
                    self._validate_value(msg, float, [(0, TIMESTAMP_2100)])
                elif "/set/rfid" in msg.topic:
                    self._validate_value(msg, str)
                elif "/set/plug_time" in msg.topic:
                    self._validate_value(msg, float)
                elif "/set/ocpp_transaction_id" in msg.topic:
                    self._validate_value(msg, int)
                elif "/set/soc_timestamp_force_update_prev" in msg.topic:
                    self._validate_value(msg, int)
                elif "/set/log" in msg.topic:
                    self._validate_value(msg, "json")
                elif "/set/ev_prev" in msg.topic:
                    self._validate_value(msg, int, [(0, float("inf"))])
                elif "/config/ev" in msg.topic:
                    self._validate_value(
                        msg, int, [(0, float("inf"))], pub_json=True)
                elif "get" in msg.topic:
                    self.process_chargepoint_get_topics(msg)
                elif "/control_parameter/" in msg.topic:
                    self.process_control_parameter_topics(msg)
                elif "/disable_after_unplug" in msg.topic:
                    self._validate_value(msg, bool, pub_json=True)
                else:
                    self.__unknown_topic(msg)
            else:
                self.__unknown_id(msg)
        except Exception:
            log.exception(f"Fehler im setdata-Modul: Topic {msg.topic}, Value: {msg.payload}")

    def process_control_parameter_topics(self, msg):
        if "/control_parameter/required_current" in msg.topic:
            if "chargepoint" in msg.topic:
                if hardware_configuration.get_hardware_configuration_setting("dc_charging"):
                    self._validate_value(msg, float, [(0, 0), (6, 32), (0, 450)])
                else:
                    self._validate_value(msg, float, [(6, 32), (0, 0)])
            elif "consumer" in msg.topic:
                self._validate_value(msg, float, [(0, float("inf"))])
        elif ("/control_parameter/phases" in msg.topic or
                "/control_parameter/template_phases" in msg.topic):
            self._validate_value(msg, int, [(0, 3)])
        elif "/control_parameter/failed_phase_switches" in msg.topic:
            self._validate_value(msg, int, [(0, 4)])
        elif ("/control_parameter/submode" in msg.topic or
                "/control_parameter/chargemode" in msg.topic):
            self._validate_value(msg, str)
        elif "/control_parameter/limit" in msg.topic:
            self._validate_value(msg, "json")
        elif "/control_parameter/current_plan" in msg.topic:
            self._validate_value(msg, int)
        elif ("/control_parameter/min_current" in msg.topic or
                "/control_parameter/reserved_power" in msg.topic or
                "/control_parameter/timestamp_switch_on_off" in msg.topic or
                "/control_parameter/timestamp_charge_start" in msg.topic or
                "/control_parameter/timestamp_last_cp_retry" in msg.topic or
                "/control_parameter/timestamp_chargemode_changed" in msg.topic or
                "/control_parameter/timestamp_last_phase_switch" in msg.topic or
                "/control_parameter/timestamp_phase_switch_buffer_start" in msg.topic):
            self._validate_value(msg, float, [(0, float("inf"))])
        elif "/control_parameter/state" in msg.topic:
            self._validate_value(msg, int, [(0, 7)])

    def process_chargepoint_get_topics(self, msg):
        if ("/get/voltages" in msg.topic):
            self._validate_value(msg, float, [(0, 500)], collection=list)
        elif ("/get/currents" in msg.topic or
              "/get/powers" in msg.topic):
            self._validate_value(msg, float, collection=list)
        elif ("/get/power_factors" in msg.topic):
            self._validate_value(msg, float, [(-1, 1)], collection=list)
        elif ("/get/frequency" in msg.topic):
            self._validate_value(msg, float, [(40, 60)])
        elif ("/get/daily_imported" in msg.topic or
                "/get/daily_exported" in msg.topic or
                "/get/charging_current" in msg.topic or
                "/get/charging_power" in msg.topic or
                "/get/charging_voltage" in msg.topic or
                "/get/max_charge_power" in msg.topic or
                "/get/imported" in msg.topic or
                "/get/exported" in msg.topic or
                "/get/soc_timestamp" in msg.topic):
            self._validate_value(msg, float, [(0, float("inf"))])
        elif "/get/max_discharge_power" in msg.topic:
            self._validate_value(msg, float, [(float("-inf"), 0)])
        elif "/get/power" in msg.topic:
            self._validate_value(msg, float)
        elif msg.topic.endswith("/get/ocpp/transaction_id"):
            self._validate_value(msg, int)
        elif "/get/phases_in_use" in msg.topic:
            self._validate_value(msg, int, [(0, 3)])
        elif (msg.topic.endswith("/get/ocpp/availability") or
              msg.topic.endswith("/get/ocpp/pending_availability")):
            try:
                value = normalize_ocpp_connector_values(decode_payload(msg.payload))
            except ValueError:
                log.error("Invalid OCPP connector values: Topic %s, Payload %s", msg.topic, msg.payload)
            else:
                Pub().pub(msg.topic.replace('set/', '', 1), value, retain=True)
            finally:
                Pub().pub(msg.topic, "")
        elif ("/get/charge_state" in msg.topic or
                "/get/unlock_blocked" in msg.topic or
                "/get/plug_state" in msg.topic or
                "/get/ocpp/remote_stop" in msg.topic or
                "/get/ocpp/remote_start" in msg.topic or
                "/get/ocpp/unlock_stop" in msg.topic or
                "/get/ocpp/tag_accepted" in msg.topic or
                "/get/ocpp/connected" in msg.topic or
                "/get/ocpp/reset" in msg.topic or
                "/get/ocpp/rfid_stop" in msg.topic):
            self._validate_value(msg, bool)
        elif "/get/fault_state" in msg.topic:
            self._validate_value(msg, int, [(0, 2)])
        elif ("/get/evse_current" in msg.topic or
              "/get/max_evse_current" in msg.topic):
            # AC-EVSE: 0, 6-32, 600-3200, DC-EVSE 0-500
            self._validate_value(msg, float, [(-3200, 3200)])
        elif ("/get/version" in msg.topic or
              "/get/current_branch" in msg.topic or
              "/get/current_commit" in msg.topic or
              "/get/ocpp/authorization_flow_status" in msg.topic or
              msg.topic.endswith("/get/ocpp/backend_message")):
            self._validate_value(msg, str)
        elif ("/get/error_timestamp" in msg.topic or
                "/get/rfid_timestamp" in msg.topic):
            self._validate_value(msg, float, [(0, TIMESTAMP_2100)])
        elif ("/get/fault_str" in msg.topic or
                "/get/state_str" in msg.topic or
                "/get/heartbeat" in msg.topic or
                "/get/rfid" in msg.topic or
                "/get/vehicle_id" in msg.topic or
                "/get/serial_number" in msg.topic or
                "/get/evse_signaling" in msg.topic):
            self._validate_value(msg, str)
        elif ("/get/soc" in msg.topic):
            self._validate_value(msg, float, [(0, 100)])
        elif ("/get/simulation" in msg.topic or
              "/get/connected_vehicle/config" in msg.topic or
              "/get/connected_vehicle/info" in msg.topic or
              "/get/connected_vehicle/soc" in msg.topic or
              "/get/ocpp/pending_transactions" in msg.topic or
              msg.topic.endswith("/get/ocpp/last_connection_settings")):
            self._validate_value(msg, "json")
        elif (msg.topic.endswith("/get/ocpp/transaction_id_tag") or
              msg.topic.endswith("/get/ocpp/previous_chargebox_id")):
            self._validate_value(msg, str)
        elif "/get/ocpp/config" in msg.topic:
            self._validate_value(msg, "json")
        else:
            self.__unknown_topic(msg)

    def process_pv_topic(self, msg: mqtt.MQTTMessage):
        """ Handler für die PV-Topics

         Parameters
        ----------

        msg:
            enthält Topic und Payload
        """
        try:
            if "openWB/set/pv/config/configured" in msg.topic:
                self._validate_value(msg, bool)
            elif ("openWB/set/pv/get/daily_exported" in msg.topic or
                    "openWB/set/pv/get/monthly_exported" in msg.topic or
                    "openWB/set/pv/get/yearly_exported" in msg.topic):
                self._validate_value(msg, float, [(0, float("inf"))])
            elif "openWB/set/pv/get/exported" in msg.topic:
                self._validate_value(msg, float, [(0, float("inf"))])
            elif "openWB/set/pv/get/power" in msg.topic:
                self._validate_value(msg, float)
            elif "openWB/set/pv/get/fault_state" in msg.topic:
                self._validate_value(msg, int, [(0, 2)])
            elif "openWB/set/pv/get/fault_str" in msg.topic:
                self._validate_value(msg, str)
            elif "/config/max_ac_out" in msg.topic:
                self._validate_value(msg, int, [(0, float("inf"))])
            elif subdata.SubData.pv_data.get(f"pv{get_index(msg.topic)}"):
                if "/get/fault_state" in msg.topic:
                    self._validate_value(msg, int, [(0, 2)])
                elif "/set/error_timer" in msg.topic:
                    self._validate_value(msg, float, [(0, float("inf"))])
                elif ("/get/fault_str" in msg.topic or
                      "/get/serial_number" in msg.topic):
                    self._validate_value(msg, str)
                elif ("/get/daily_exported" in msg.topic or
                        "/get/monthly_exported" in msg.topic or
                        "/get/yearly_exported" in msg.topic or
                        "/get/energy" in msg.topic):
                    self._validate_value(msg, float, [(0, float("inf"))])
                elif ("/get/exported" in msg.topic or
                      "/get/imported" in msg.topic):
                    self._validate_value(msg, float, [(0, float("inf"))])
                elif "/get/power" in msg.topic:
                    self._validate_value(msg, float)
                elif "/get/currents" in msg.topic:
                    self._validate_value(msg, float, collection=list)
                else:
                    self.__unknown_topic(msg)
            else:
                self.__unknown_id(msg)
        except Exception:
            log.exception(f"Fehler im setdata-Modul: Topic {msg.topic}, Value: {msg.payload}")

    def process_bat_topic(self, msg: mqtt.MQTTMessage):
        """ Handler für die Hausspeicher-Topics

         Parameters
        ----------

        msg:
            enthält Topic und Payload
        """
        try:
            if ("openWB/set/bat/config/bat_control_activated" in msg.topic or
                "openWB/set/bat/config/price_limit_activated" in msg.topic or
                "openWB/set/bat/config/price_charge_activated" in msg.topic or
                "openWB/set/bat/config/configured" in msg.topic or
                "openWB/set/bat/get/power_limit_controllable" in msg.topic or
                    "openWB/set/bat/set/regulate_up" in msg.topic or
                    "openWB/set/bat/set/hysteresis_discharge" in msg.topic):
                self._validate_value(msg, bool)
            elif re.search("^openWB/set/bat/[0-9]+/get/max_charge_power$", msg.topic) is not None:
                self._validate_value(msg, float, [(0, float("inf"))])
            elif re.search("^openWB/set/bat/[0-9]+/get/max_discharge_power$", msg.topic) is not None:
                self._validate_value(msg, float, [(None, 0)])
            elif (re.search("openWB/set/bat/[0-9]+/get/state_str$", msg.topic) is not None):
                self._validate_value(msg, str)
            elif ("openWB/set/bat/config/price_limit" in msg.topic or
                  "openWB/set/bat/config/charge_limit" in msg.topic):
                self._validate_value(msg, float, [(0, 99.99)])
            elif ("openWB/set/bat/config/bat_control_min_soc" in msg.topic or
                  "openWB/set/bat/config/bat_control_max_soc" in msg.topic):
                self._validate_value(msg, int, [(0, 100)])
            elif "openWB/set/bat/set/charging_power_left" in msg.topic:
                self._validate_value(msg, float)
            elif "openWB/set/bat/set/current_state" in msg.topic:
                self._validate_value(msg, str)
            elif "openWB/set/bat/get/soc" in msg.topic:
                self._validate_value(msg, float, [(0, 100)])
            elif ("openWB/set/bat/get/power" in msg.topic or
                    "openWB/set/bat/set/power_limit" in msg.topic):
                self._validate_value(msg, float)
            elif ("openWB/set/bat/get/imported" in msg.topic or
                    "openWB/set/bat/get/exported" in msg.topic or
                    "openWB/set/bat/get/daily_exported" in msg.topic or
                    "openWB/set/bat/get/daily_imported" in msg.topic):
                self._validate_value(msg, float, [(0, float("inf"))])
            elif "openWB/set/bat/get/fault_state" in msg.topic:
                self._validate_value(msg, int, [(0, 2)])
            elif ("openWB/set/bat/get/fault_str" in msg.topic or
                  "openWB/set/bat/config/power_limit_mode" in msg.topic or
                  "openWB/set/bat/config/power_limit_condition" in msg.topic or
                  "openWB/set/bat/config/manual_mode" in msg.topic):
                self._validate_value(msg, str)
            elif re.search("^openWB/set/bat/[0-9]+/config/max_power$", msg.topic) is not None:
                self._validate_value(msg, float, [(0, float("inf"))])
            elif "/config" in msg.topic:
                self._validate_value(msg, "json")
            elif "/get/power" in msg.topic:
                self._validate_value(msg, float)
            elif subdata.SubData.bat_data.get(f"bat{get_index(msg.topic)}"):
                if ("/get/imported" in msg.topic or
                        "/get/exported" in msg.topic or
                        "/get/daily_exported" in msg.topic or
                        "/get/daily_imported" in msg.topic):
                    self._validate_value(msg, float, [(0, float("inf"))])
                elif "/get/currents" in msg.topic:
                    self._validate_value(msg, float, collection=list)
                elif "/get/soc" in msg.topic:
                    self._validate_value(msg, float, [(0, 100)])
                elif "/get/fault_state" in msg.topic:
                    self._validate_value(msg, int, [(0, 2)])
                elif "/set/error_timer" in msg.topic:
                    self._validate_value(msg, float, [(0, float("inf"))])
                elif ("/get/fault_str" in msg.topic or
                      "/get/serial_number" in msg.topic):
                    self._validate_value(msg, str)
                elif "/set/power_limit_controllable" in msg.topic:
                    self._validate_value(msg, bool)
                elif "/set/power_limit" in msg.topic:
                    self._validate_value(msg, float)
                elif "/set/evu_power" in msg.topic:
                    self._validate_value(msg, float)
                else:
                    self.__unknown_topic(msg)
            else:
                self.__unknown_id(msg)
        except Exception:
            log.exception(f"Fehler im setdata-Modul: Topic {msg.topic}, Value: {msg.payload}")

    def process_general_topic(self, msg: mqtt.MQTTMessage):
        """ Handler für die Allgemeinen-Topics

         Parameters
        ----------

        msg:
            enthält Topic und Payload
        """
        try:
            if "openWB/set/general/extern_display_mode" in msg.topic:
                self._validate_value(msg, str)
            elif ("openWB/set/general/http_api" in msg.topic or
                  "openWB/set/general/modbus_control" in msg.topic or
                  "openWB/set/general/extern" in msg.topic or
                  "openWB/set/general/legacy_smarthome_active" in msg.topic or
                  "openWB/set/general/allow_unencrypted_access" in msg.topic):
                self._validate_value(msg, bool)
            elif "openWB/set/general/control_interval" in msg.topic:
                self._validate_value(msg, int, [(10, 10), (20, 20), (60, 60)])
            elif "openWB/set/general/chargemode_config/unbalanced_load_limit" in msg.topic:
                self._validate_value(msg, int, [(10, 32)])
            elif ("openWB/set/general/chargemode_config/unbalanced_load" in msg.topic or
                  "openWB/set/general/chargemode_config/surplus/feed_in_limit" in msg.topic or
                  "openWB/set/general/chargemode_config/surplus/vehicle/retry_failed_phase_switches" in msg.topic or
                  "openWB/set/general/chargemode_config/bat/power_discharge_active" in msg.topic or
                    "openWB/set/general/chargemode_config/bat/power_reserve_active" in msg.topic):
                self._validate_value(msg, bool)
            elif ("openWB/set/general/chargemode_config/surplus/feed_in_yield" in msg.topic or
                    "openWB/set/general/chargemode_config/surplus/vehicle/switch_on_threshold" in msg.topic or
                    "openWB/set/general/chargemode_config/surplus/vehicle/switch_on_delay" in msg.topic or
                    "openWB/set/general/chargemode_config/surplus/vehicle/switch_off_delay" in msg.topic or
                    "openWB/set/general/chargemode_config/surplus/consumer/switch_on_delay" in msg.topic or
                    "openWB/set/general/chargemode_config/surplus/consumer/switch_off_delay" in msg.topic):
                self._validate_value(msg, int, [(0, float("inf"))])
            elif ("openWB/set/general/chargemode_config/surplus/vehicle/switch_off_threshold" in msg.topic or
                    "openWB/set/general/chargemode_config/surplus/consumer/switch_off_threshold" in msg.topic):
                self._validate_value(msg, float)
            elif "openWB/set/general/chargemode_config/surplus/vehicle/phase_switch_delay" in msg.topic:
                self._validate_value(msg, int, [(5, 180)])
            elif "openWB/set/general/chargemode_config/surplus/control_range" in msg.topic:
                self._validate_value(msg, int, collection=list)
            elif ("openWB/set/general/chargemode_config/bat/min_soc" in msg.topic or
                    "openWB/set/general/chargemode_config/bat/max_soc" in msg.topic):
                self._validate_value(msg, int, [(0, 100)])
            elif ("openWB/set/general/chargemode_config/bat/power_discharge" in msg.topic or
                    "openWB/set/general/chargemode_config/bat/power_reserve" in msg.topic):
                self._validate_value(msg, float, [(0, float("inf"))])
            elif "openWB/set/general/chargemode_config/bat/mode" in msg.topic:
                self._validate_value(msg, str)
            elif "openWB/set/general/chargemode_config/" in msg.topic and "/phases_to_use" in msg.topic:
                self._validate_value(msg, int, [(1, 1), (3, 3)])
            elif ("openWB/set/general/grid_protection_configured" in msg.topic or
                    "openWB/set/general/grid_protection_active" in msg.topic):
                self._validate_value(msg, bool)
            elif "openWB/set/general/grid_protection_timestamp" in msg.topic:
                self._validate_value(msg, float, [(0, TIMESTAMP_2100)])
            elif "openWB/set/general/grid_protection_random_stop" in msg.topic:
                self._validate_value(msg, int, [(0, 90)])
            elif "openWB/set/general/prices/fixed_price" in msg.topic:
                self._validate_value(msg, float, [(0, 99.99)])
            elif "openWB/set/general/prices/cost_mode" in msg.topic:
                self._validate_value(msg, str)
            elif "openWB/set/general/range_unit" in msg.topic:
                self._validate_value(msg, str)
            elif "openWB/set/general/temporary_charge_templates_active" in msg.topic:
                self._validate_value(msg, bool)
            elif "openWB/set/general/web_theme" in msg.topic:
                self._validate_value(msg, "json")
            elif ("openWB/set/general/charge_log_data_config" in msg.topic or
                  "openWB/set/general/charge_log_templates" in msg.topic):
                self._validate_value(msg, "json")
            else:
                self.__unknown_topic(msg)
        except Exception:
            log.exception(f"Fehler im setdata-Modul: Topic {msg.topic}, Value: {msg.payload}")

    def process_io_topic(self, msg: mqtt.MQTTMessage):
        """ Handler für die Allgemeinen-Topics

         Parameters
        ----------

        msg:
            enthält Topic und Payload
        """
        try:
            if "config" in msg.topic:
                self._validate_value(msg, "json")
            elif ("get/digital_input" in msg.topic or
                  "get/analog_input" in msg.topic or
                  "get/digital_output" in msg.topic or
                  "get/analog_output" in msg.topic or
                  "set/digital_output" in msg.topic or
                  "set/analog_output" in msg.topic):
                self._validate_value(msg, "json")
            elif "get/fault_state" in msg.topic:
                self._validate_value(msg, int, [(0, 2)])
            elif "get/fault_str" in msg.topic:
                self._validate_value(msg, str)
            elif "/timestamp" in msg.topic:
                self._validate_value(msg, float, [(0, TIMESTAMP_2100)])
            else:
                self.__unknown_topic(msg)
        except Exception:
            log.exception(f"Fehler im setdata-Modul: Topic {msg.topic}, Value: {msg.payload}")

    def process_mqtt_topic(self, msg: mqtt.MQTTMessage):
        if "openWB/set/mqtt/chargepoint/" in msg.topic:
            self.process_chargepoint_get_topics(msg)
        elif "openWB/set/mqtt/consumer/" in msg.topic:
            if re.search("openWB/set/mqtt/consumer/[0-9]+/set/switch", msg.topic) is not None:
                self._validate_value(msg, bool)
            elif re.search("openWB/set/mqtt/consumer/[0-9]+/set/"
                           + "(power|bat_power|bat_soc|cp_power|evu_power|home_consumption|pv_power)",
                           msg.topic) is not None:
                self._validate_value(msg, float)
            else:
                self.process_consumer_topic(msg)
        elif "openWB/set/mqtt/counter/" in msg.topic:
            self.process_counter_topic(msg)
        elif "openWB/set/mqtt/bat/" in msg.topic:
            self.process_bat_topic(msg)
        elif "openWB/set/mqtt/pv/" in msg.topic:
            self.process_pv_topic(msg)
        elif "openWB/set/mqtt/vehicle/" in msg.topic:
            self.process_vehicle_topic(msg)
        elif "openWB/set/mqtt/loadmanager/" in msg.topic:
            self.loadmanager_topic(msg)

    def process_optional_topic(self, msg: mqtt.MQTTMessage):
        """ Handler für die Optionalen-Topics

         Parameters
        ----------

        msg:
            enthält Topic und Payload
        """
        try:
            pricing_regex = ("openWB/set/optional/ep/"
                             "(flexible_tariff|grid_fee|pv_price|bat_price|feed_in_price|cp_price)/")
            if re.search(pricing_regex, msg.topic) is not None:
                if re.search(f"{pricing_regex}provider$", msg.topic) is not None:
                    self._validate_value(msg, "json")
                elif re.search(f"{pricing_regex}get/prices$", msg.topic) is not None:
                    self._validate_value(msg, "json")
                elif re.search(f"{pricing_regex}get/price$", msg.topic) is not None:
                    self._validate_value(msg, float)
                elif re.search(f"{pricing_regex}get/fault_state$", msg.topic) is not None:
                    self._validate_value(msg, int, [(0, 2)])
                elif re.search(f"{pricing_regex}get/next_query_time$", msg.topic) is not None:
                    self._validate_value(msg, int)
                elif re.search(f"{pricing_regex}get/last_update_time$", msg.topic) is not None:
                    self._validate_value(msg, int)
                elif re.search(f"{pricing_regex}get/force_update$", msg.topic) is not None:
                    self._validate_value(msg, bool)
                elif re.search(f"{pricing_regex}get/fault_str$", msg.topic) is not None:
                    self._validate_value(msg, str)
            elif "openWB/set/optional/ep/get/prices" in msg.topic:
                self._validate_value(msg, "json")
            elif ("openWB/set/optional/ep/configured" in msg.topic or
                  "openWB/set/optional/ep/controllable" in msg.topic):
                self._validate_value(msg, bool)
            elif "openWB/set/optional/forecast/configured" in msg.topic:
                self._validate_value(msg, bool)
            elif "openWB/set/optional/forecast/provider" in msg.topic:
                self._validate_value(msg, "json")
            elif "openWB/set/optional/forecast/get/values" in msg.topic:
                self._validate_value(msg, "json")
            elif "openWB/set/optional/forecast/get/today_values" in msg.topic:
                self._validate_value(msg, "json")
            elif "openWB/set/optional/forecast/get/tomorrow_values" in msg.topic:
                self._validate_value(msg, "json")
            elif "openWB/set/optional/forecast/get/daily_kwh" in msg.topic:
                self._validate_value(msg, "json")
            elif "openWB/set/optional/forecast/get/today_kwh" in msg.topic:
                self._validate_value(msg, float)
            elif "openWB/set/optional/forecast/get/tomorrow_kwh" in msg.topic:
                self._validate_value(msg, float)
            elif "openWB/set/optional/forecast/get/next_query_time" in msg.topic:
                self._validate_value(msg, int)
            elif "openWB/set/optional/forecast/get/last_update_time" in msg.topic:
                self._validate_value(msg, int)
            elif "openWB/set/optional/forecast/get/fault_state" in msg.topic:
                self._validate_value(msg, int, [(0, 2)])
            elif "openWB/set/optional/forecast/get/fault_str" in msg.topic:
                self._validate_value(msg, str)
            elif "openWB/set/optional/forecast/get/force_update" in msg.topic:
                self._validate_value(msg, bool)
            elif "module_update_completed" in msg.topic:
                self._validate_value(msg, bool)
            elif "openWB/set/optional/ocpp/config" in msg.topic:
                self._validate_value(msg, "json")
            elif "openWB/set/optional/monitoring" in msg.topic:
                self._validate_value(msg, "json")
            elif re.search("^openWB/set/optional/rfid/tags/[^/]+$", msg.topic) is not None:
                if decode_payload(msg.payload) is None:
                    # null entfernt den ID-Tag, leere Payloads werden vor der Verarbeitung verworfen
                    Pub().pub(msg.topic.replace("set/", "", 1), "")
                    Pub().pub(msg.topic, "")
                else:
                    self._validate_value(msg, "json")
            elif "openWB/set/optional/rfid/active" in msg.topic:
                self._validate_value(msg, bool)
            elif "openWB/set/optional/int_display/rotation" in msg.topic:
                self._validate_value(msg, int, [(0, 0), (90, 90), (180, 180), (270, 270)])
            elif ("openWB/set/optional/int_display/active" in msg.topic or
                  "openWB/set/optional/ocpp/boot_notification_sent" in msg.topic or
                  "openWB/set/optional/int_display/on_if_plugged_in" in msg.topic or
                  "openWB/set/optional/int_display/only_local_charge_points" in msg.topic or
                  "openWB/set/optional/int_display/pin_active" in msg.topic):
                self._validate_value(msg, bool)
            elif "openWB/set/optional/int_display/pin_code" in msg.topic:
                self._validate_value(msg, str)
            elif "openWB/set/optional/int_display/standby" in msg.topic:
                self._validate_value(msg, int, [(0, 600)])
            elif "openWB/set/optional/int_display/theme" in msg.topic:
                self._validate_value(msg, "json")
            elif "openWB/set/optional/led/active" in msg.topic:
                self._validate_value(msg, bool)
            else:
                self.__unknown_topic(msg)
        except Exception:
            log.exception(f"Fehler im setdata-Modul: Topic {msg.topic}, Value: {msg.payload}")

    def process_counter_topic(self, msg: mqtt.MQTTMessage):
        """ Handler für die Zähler-Topics

         Parameters
        ----------

        msg:
            enthält Topic und Payload
        """
        try:
            if ("openWB/set/counter/config/consider_less_charging" in msg.topic or
                    "openWB/set/counter/set/loadmanagement_active" in msg.topic):
                self._validate_value(msg, bool)
            elif "openWB/set/counter/set/invalid_home_consumption" in msg.topic:
                self._validate_value(msg, int, [(0, 3)])
            elif ("openWB/set/counter/set/home_consumption" in msg.topic or
                  "openWB/set/counter/set/not_in_home_consumption" in msg.topic or
                  "openWB/set/counter/set/unmeasured_home_consumption" in msg.topic or
                  "openWB/set/counter/set/imported_home_consumption" in msg.topic or
                  "openWB/set/counter/set/daily_yield_home_consumption" in msg.topic or
                  "openWB/set/counter/set/disengageable_smarthome_power" in msg.topic):
                self._validate_value(msg, float, [(0, float("inf"))])
            elif ("openWB/set/counter/get/hierarchy" in msg.topic or
                  "openWB/set/counter/get/loadmanagement_prios" in msg.topic):
                self._validate_value(msg, None)
            elif "openWB/set/counter/set/simulation" in msg.topic:
                self._validate_value(msg, "json")
            elif "/set/consumption_left" in msg.topic:
                self._validate_value(msg, float)
            elif "/module" in msg.topic:
                self._validate_value(msg, "json")
            elif "/config/max_currents" in msg.topic:
                self._validate_value(msg, int, [(6, 1500)], collection=list)
            elif ("/config/max_total_power" in msg.topic or
                  "/config/max_power_errorcase" in msg.topic):
                self._validate_value(msg, int, [(0,  float("inf"))])
            elif ("/config/is_home_consumption_counter" in msg.topic):
                self._validate_value(msg, str)
            elif subdata.SubData.counter_data.get(f"counter{get_index(msg.topic)}"):
                if ("/get/powers" in msg.topic or
                        "/get/currents" in msg.topic):
                    self._validate_value(
                        msg, float, collection=list)
                elif ("/get/voltages" in msg.topic):
                    self._validate_value(
                        msg, float, [(0, 500)], collection=list)
                elif ("/get/power_factors" in msg.topic):
                    self._validate_value(
                        msg, float, [(-1, 1)], collection=list)
                elif ("/get/power_average" in msg.topic
                        or "/get/frequency" in msg.topic
                        or "/get/daily_exported" in msg.topic
                        or "/get/daily_imported" in msg.topic
                        or "/get/imported" in msg.topic
                        or "/get/exported" in msg.topic):
                    self._validate_value(
                        msg, float, [(0, float("inf"))])
                elif "/get/fault_state" in msg.topic:
                    self._validate_value(msg, int, [(0, 2)])
                elif "/set/error_timer" in msg.topic:
                    self._validate_value(msg, float, [(0, float("inf"))])
                elif ("/get/fault_str" in msg.topic or
                      "/get/serial_number" in msg.topic):
                    self._validate_value(msg, str)
                elif ("/get/power" in msg.topic or
                      "/get/local_power" in msg.topic):
                    self._validate_value(
                        msg, float, [(float("-inf"), float("inf"))])
                elif "/get/soc" in msg.topic:
                    self._validate_value(msg, float, [(0, 100)])
                elif ("/set/reserved_surplus" in msg.topic or
                      "set/released_surplus" in msg.topic):
                    self._validate_value(msg, float)
                else:
                    self.__unknown_topic(msg)
            else:
                self.__unknown_id(msg)
        except Exception:
            log.exception(f"Fehler im setdata-Modul: Topic {msg.topic}, Value: {msg.payload}")

    def process_log_topic(self, msg: mqtt.MQTTMessage):
        """Handler für die Log-Topics

         Parameters
        ----------

        msg:
            enthält Topic und Payload
        """
        try:
            if ("openWB/set/log/" and "data" in msg.topic or
                    "openWB/set/log/daily" in msg.topic or
                    "openWB/set/log/monthly" in msg.topic or
                    "openWB/set/log/yearly" in msg.topic):
                self._validate_value(msg, "json", retain=False)
            else:
                self.__unknown_topic(msg)
        except Exception:
            log.exception(f"Fehler im setdata-Modul: Topic {msg.topic}, Value: {msg.payload}")

    def process_graph_topic(self, msg: mqtt.MQTTMessage):
        """Handler für die Graph-Topics

         Parameters
        ----------
        msg:
            enthält Topic und Payload
        """
        try:
            if ("alllivevaluesJson" in msg.topic or
                    "openWB/set/graph/lastlivevaluesJson" in msg.topic):
                self._validate_value(msg, "json")
            elif "config" in msg.topic:
                if "duration" in msg.topic:
                    self._validate_value(msg, int, [(10, 120)])
            else:
                self.__unknown_topic(msg)
        except Exception:
            log.exception(f"Fehler im setdata-Modul: Topic {msg.topic}, Value: {msg.payload}")

    def process_system_topic(self, msg: mqtt.MQTTMessage):
        """Handler für die System-Topics

         Parameters
        ----------
        msg:
            enthält Topic und Payload
        """
        try:
            if ("openWB/set/system/lastlivevaluesJson" in msg.topic or
                    "openWB/set/system/backup_cloud/config" in msg.topic):
                self._validate_value(msg, "json")
            elif ("openWB/set/system/boot_done" in msg.topic or
                    "openWB/set/system/perform_update" in msg.topic or
                    "openWB/set/system/wizard_done" in msg.topic or
                    "openWB/set/system/update_in_progress" in msg.topic or
                    "openWB/set/system/log_data_ready" in msg.topic or
                    "openWB/set/system/backup_cloud/backup_before_update" in msg.topic or
                    "openWB/set/system/installAssistantDone" in msg.topic or
                    "openWB/set/system/dataprotection_acknowledged" in msg.topic or
                    "openWB/set/system/update_feedback" == msg.topic or
                    "openWB/set/system/usage_terms_acknowledged" in msg.topic or
                    "openWB/set/system/update_config_completed" in msg.topic or
                    "openWB/set/system/security/user_management_active" in msg.topic):
                self._validate_value(msg, bool)
            elif ("openWB/set/system/version" in msg.topic or
                    "openWB/set/system/backup_password" in msg.topic):
                self._validate_value(msg, str)
            elif "openWB/set/system/time" in msg.topic:
                self._validate_value(msg, float)
            elif "openWB/set/system/datastore_version" in msg.topic:
                self._validate_value(msg, int, [(0, UpdateConfig.DATASTORE_VERSION)], collection=list)
            elif "openWB/set/system/file_operation_version" in msg.topic:
                self._validate_value(msg, int, [(0, FilesystemMigrations.FILE_OPERATION_VERSION)], collection=list)
            elif "openWB/set/system/GetRemoteSupport" in msg.topic:
                # Server-Topic enthält kein json-Payload.
                payload = msg.payload.decode("utf-8")
                if isinstance(payload, str):
                    Pub().pub(msg.topic.replace('set/', '', 1), payload)
                    Pub().pub(msg.topic, "")
                else:
                    log.error(f"Payload ungültig: Topic {msg.topic}, Payload {payload} sollte ein String sein.")
                    Pub().pub(msg.topic, "")
            elif "openWB/set/system/debug_level" in msg.topic:
                self._validate_value(msg, int, [(10, 10), (20, 20), (30, 30)])
            elif ("openWB/set/system/ip_address" in msg.topic or
                  "openWB/set/system/hostname" in msg.topic or
                  "openWB/set/system/release_train" in msg.topic):
                self._validate_value(msg, str)
            elif ("openWB/set/system/mqtt/bridge/" in msg.topic or
                  msg.topic == "openWB/set/system/pnp_ip"):
                self._validate_value(msg, "json")
            elif "openWB/set/system/mqtt/valid_partner_ids" == msg.topic:
                self._validate_value(msg, str, collection=list)
            elif "openWB/set/system/secondary_auto_update" == msg.topic:
                self._validate_value(msg, bool)
            elif "configurable" in msg.topic:
                self._validate_value(msg, None)
            elif "device" in msg.topic:
                if "component" in msg.topic:
                    if "/simulation" in msg.topic:
                        self._validate_value(msg, "json")
                    elif "/config" in msg.topic:
                        self._validate_value(msg, "json")
                    else:
                        self.__unknown_topic(msg)
                elif "/config" in msg.topic:
                    self._validate_value(msg, "json")
                elif "/error_timestamp" in msg.topic:
                    self._validate_value(msg, float, [(0, TIMESTAMP_2100)])
                elif "/get/fault_state" in msg.topic:
                    self._validate_value(msg, int, [(0, 2)])
                elif "/get/fault_str" in msg.topic:
                    self._validate_value(msg, str)
                elif "module_update_completed" in msg.topic:
                    self._validate_value(msg, bool)
                else:
                    self.__unknown_topic(msg)
            elif "io" in msg.topic:
                if "/config" in msg.topic:
                    self._validate_value(msg, "json")
                elif "/set/manual/analog_output" in msg.topic:
                    self._validate_value(msg, float)
                elif "/set/manual/digital_output" in msg.topic:
                    self._validate_value(msg, bool)
            else:
                # hier kommen auch noch alte Topics ohne json-Format an.
                # log.error("Unbekanntes set-Topic: "+str(msg.topic)+", "+
                # str(json.loads(str(msg.payload.decode("utf-8")))))
                Pub().pub(msg.topic, "")
        except Exception:
            log.exception(f"Fehler im setdata-Modul: Topic {msg.topic}, Value: {msg.payload}")

    def process_command_topic(self, msg: mqtt.MQTTMessage):
        """Handler für die Befehl-Topics

         Parameters
        ----------
        msg:
            enthält Topic und Payload
        """
        try:
            if "openWB/set/command/max_id" in msg.topic:
                self._validate_value(msg, int, [(-1, float("inf"))])
            elif "todo" in msg.topic:
                if subdata.SubData.system_data["system"].data["security"]["user_management_active"]:
                    payload = decode_payload(msg.payload)
                    if msg.topic.split("/")[-1] != payload["command"]:
                        log.warning(f'Keine Berechtigung für den Befehl: {payload["command"]}')
                        return
                self._validate_value(msg, "json")
            elif "messages" in msg.topic:
                self._validate_value(msg, "json")
            elif "command_completed" in msg.topic:
                self._validate_value(msg, bool)
            else:
                self.__unknown_topic(msg)
        except Exception:
            log.exception(f"Fehler im setdata-Modul: Topic {msg.topic}, Value: {msg.payload}")

    def process_internal_chargepoint_topic(self, msg):
        try:
            if "data/cp_interruption_duration" in msg.topic:
                self._validate_value(msg, int, [(0, float("inf"))])
            elif "data/parent_cp" in msg.topic:
                if decode_payload(msg.payload) is None:
                    self._validate_value(msg, str)
                else:
                    for cp in subdata.SubData.cp_data.values():
                        if cp.chargepoint.data.config.type == "internal_openwb":
                            if int(get_index(msg.topic)) == cp.chargepoint.data.config.configuration["duo_num"]:
                                self._validate_value(msg, str)
                                break
                    else:
                        log.error("Kein interner Ladepunkt konfiguriert, dem ein parent_cp zugeordnet werden kann.")
            elif "data/set_current" in msg.topic:
                self._validate_value(msg, float, [(0, 0), (6, 32)])
            elif "data/phases_to_use" in msg.topic:
                self._validate_value(msg, int, [(1, 3)])
            elif "data/trigger_phase_switch" in msg.topic:
                self._validate_value(msg, bool)
            elif "get" in msg.topic:
                self.process_chargepoint_get_topics(msg)
            elif msg.topic.endswith("/last_tag_timestamp"):
                self._validate_value(msg, float, [(0, TIMESTAMP_2100)])
            elif "last_tag" in msg.topic:
                self._validate_value(msg, str)
            else:
                self._validate_value(msg, "json")
        except Exception:
            log.exception(f"Fehler im setdata-Modul: Topic {msg.topic}, Value: {msg.payload}")

    def process_wallbox_socket_topic(self, msg):
        try:
            suffix = msg.topic.removeprefix("openWB/set/internal_socket/")
            if suffix in ("data/set_state", "data/detected", "get/state"):
                self._validate_value(msg, bool)
            elif suffix == "get/error_timestamp":
                self._validate_value(msg, float, [(0, TIMESTAMP_2100)])
            elif suffix == "get/fault_state":
                self._validate_value(msg, int, [(0, 2)])
            elif suffix in ("data/last_tag", "get/fault_str", "get/rfid"):
                self._validate_value(msg, str)
            elif suffix in ("get/power", "get/imported", "get/exported"):
                self._validate_value(msg, float)
            elif suffix in ("get/currents", "get/voltages", "get/powers"):
                self._validate_value(msg, "json")
            else:
                self.__unknown_topic(msg)
        except Exception:
            log.exception(f"Fehler im setdata-Modul: Topic {msg.topic}, Value: {msg.payload}")

    def process_legacy_smart_home_topic(self, msg):
        """Handler für die alten SmartHome-Topics

         Parameters
        ----------
        msg:
            enthält Topic und Payload
        """
        try:
            if ("openWB/set/LegacySmartHome/config" in msg.topic or "openWB/set/LegacySmartHome/Devices" in msg.topic):
                index = get_index(msg.topic)
                if "openWB/set/LegacySmartHome/config" in msg.topic:
                    Pub().pub(msg.topic.replace('openWB/set/', 'openWB/', 1), msg.payload.decode("utf-8"),
                              retain=True, no_json=True)
                    Pub().pub(msg.topic, "", no_json=True)
                    with open(self._get_ramdisk_path()/"rereadsmarthomedevices", 'w') as f:
                        f.write(str(1))
                    if f"openWB/set/LegacySmartHome/config/set/Devices/{index}/mode" in msg.topic:
                        with open(self._get_ramdisk_path()/f"smarthome_device_manual_{index}", 'w') as f:
                            f.write(str(decode_payload(msg.payload)))
                    if f"openWB/set/LegacySmartHome/config/set/Devices/{index}/device_manual_control" in msg.topic:
                        with open(self._get_ramdisk_path()/f"smarthome_device_manual_control_{index}", 'w') as f:
                            f.write(str(decode_payload(msg.payload)))
                    if f"openWB/set/LegacySmartHome/config/set/Devices/{index}/manueb" in msg.topic:
                        manueb = int(msg.payload)
                        with open(self._get_ramdisk_path()/f"smarthome_device_manual_ueb_{index}", 'w') as f:
                            f.write(str(manueb))
                elif (f"openWB/set/LegacySmartHome/Devices/{index}/Ueberschuss" in msg.topic or
                        f"openWB/set/LegacySmartHome/Devices/{index}/ReqRelay" in msg.topic or
                        f"openWB/set/LegacySmartHome/Devices/{index}/Aktpower" in msg.topic or
                        f"openWB/set/LegacySmartHome/Devices/{index}/Powerc" in msg.topic or
                        f"openWB/set/LegacySmartHome/Devices/{index}/Tempa" in msg.topic or
                        f"openWB/set/LegacySmartHome/Devices/{index}/Tempb" in msg.topic or
                        f"openWB/set/LegacySmartHome/Devices/{index}/Tempc" in msg.topic):
                    self._validate_value(msg, None)
                    # diese topics werden im Smarthomemodul mqtt bearbeitet
            else:
                self.__unknown_topic(msg)
        except Exception:
            log.exception(f"Fehler im setdata-Modul: Topic {msg.topic}, Value: {msg.payload}")

    def process_consumer_topic(self, msg):
        try:
            if ("openWB/set/consumer/get/imported" in msg.topic or
                    "openWB/set/consumer/get/exported" in msg.topic or
                    "openWB/set/consumer/get/power" in msg.topic or
                    "openWB/set/consumer/get/daily_imported" in msg.topic or
                    "openWB/set/consumer/get/daily_exported" in msg.topic):
                self._validate_value(msg, float)
            elif re.search("openWB/set/consumer/[0-9]+/config$", msg.topic) is not None:
                self._validate_value(msg, "json")
            elif subdata.SubData.consumer_data.get(f"consumer{get_index(msg.topic)}"):
                if (re.search("openWB/set/consumer/[0-9]+/module$", msg.topic) is not None or
                    re.search("openWB/set/consumer/[0-9]+/module/simulation$", msg.topic) is not None or
                    re.search("openWB/set/consumer/[0-9]+/config$", msg.topic) is not None or
                        re.search("openWB/set/consumer/[0-9]+/usage$", msg.topic) is not None):
                    self._validate_value(msg, "json")
                elif re.search("openWB/set/consumer/[0-9]+/extra_meter$", msg.topic) is not None:
                    self._validate_value(msg, int)
                elif (re.search("consumer/[0-9]+/set/power$", msg.topic) is not None or
                        re.search("consumer/[0-9]+/set/current$", msg.topic) is not None or
                        re.search("consumer/[0-9]+/set/on_time$", msg.topic) is not None or
                        re.search("consumer/[0-9]+/set/plug_time$", msg.topic) is not None or
                        re.search("consumer/[0-9]+/set/rfid_power_end$", msg.topic) is not None or
                        re.search("consumer/[0-9]+/set/timestamp_last_current_set$", msg.topic) is not None or
                        re.search("consumer/[0-9]+/set/timestamp_wrote_last_on_time$", msg.topic) is not None or
                        re.search("consumer/[0-9]+/set/rfid_timestamp$", msg.topic) is not None or
                        re.search("consumer/[0-9]+/get/power$", msg.topic) is not None or
                        re.search("consumer/[0-9]+/get/rfid_timestamp$", msg.topic) is not None or
                        re.search("consumer/[0-9]+/get/set_power$", msg.topic) is not None):
                    self._validate_value(msg, float)
                elif re.search("consumer/[0-9]+/set/error_timer$", msg.topic) is not None:
                    self._validate_value(msg, float, [(0, float("inf"))])
                elif (re.search("consumer/[0-9]+/get/currents$", msg.topic) is not None or
                      re.search("consumer/[0-9]+/get/voltages$", msg.topic) is not None or
                      re.search("consumer/[0-9]+/get/powers$", msg.topic) is not None):
                    self._validate_value(msg, float, collection=list)
                elif re.search("consumer/[0-9]+/get/temperatures$", msg.topic) is not None:
                    # Preserve positions for optional sensors that currently have no reading.
                    self._validate_value(msg, (int, float, type(None)), collection=list)
                elif (re.search("consumer/[0-9]+/get/exported$", msg.topic) is not None or
                      re.search("consumer/[0-9]+/get/imported$", msg.topic) is not None or
                      re.search("consumer/[0-9]+/get/daily_exported$", msg.topic) is not None or
                      re.search("consumer/[0-9]+/get/daily_imported$", msg.topic) is not None):
                    self._validate_value(msg, float, [(0, float("inf"))])
                elif (re.search("consumer/[0-9]+/get/fault_state$", msg.topic) is not None or
                      re.search("consumer/get/fault_state$", msg.topic) is not None):
                    self._validate_value(msg, int, [(0, 2)])
                elif (re.search("consumer/get/fault_str$", msg.topic) is not None or
                      re.search("consumer/[0-9]+/get/fault_str$", msg.topic) is not None or
                      re.search("consumer/[0-9]+/get/state_str$", msg.topic) is not None or
                      re.search("consumer/[0-9]+/get/rfid$", msg.topic) is not None or
                      re.search("consumer/[0-9]+/set/rfid$", msg.topic) is not None or
                      re.search("consumer/[0-9]+/set/wait_for_start_state$", msg.topic) is not None):
                    self._validate_value(msg, str)
                elif (re.search("consumer/[0-9]+/get/charge_state$", msg.topic) is not None or
                      re.search("consumer/[0-9]+/get/plug_state$", msg.topic) is not None or
                      re.search("consumer/[0-9]+/set/rfid_power_seen$", msg.topic) is not None or
                      re.search("consumer/[0-9]+/get/state$", msg.topic) is not None):
                    self._validate_value(msg, bool)
                elif re.search("consumer/[0-9]+/set/phases_to_use$", msg.topic) is not None:
                    self._validate_value(msg, int, [(0, 3)])
                elif re.search("consumer/[0-9]+/control_parameter/", msg.topic) is not None:
                    self.process_control_parameter_topics(msg)
                else:
                    self.__unknown_topic(msg)
            else:
                self.__unknown_id(msg)
        except Exception:
            log.exception(f"Fehler im setdata-Modul: Topic {msg.topic}, Value: {msg.payload}")

    def _get_ramdisk_path(self) -> Path:
        return Path(__file__).resolve().parents[2]/"ramdisk"

    def loadmanager_topic(self, msg: mqtt.MQTTMessage):
        """ Handler für die LoadManager-Topics

         Parameters
        ----------
        msg:
            enthält Topic und Payload
        """
        try:
            if re.search("^openWB/set/mqtt/loadmanager/[0-9]+/set/loadmanager$", msg.topic) is not None:
                self._validate_value(msg, "json")
            else:
                self.__unknown_topic(msg)
        except Exception:
            log.exception(f"Fehler im setdata-Modul: Topic {msg.topic}, Value: {msg.payload}")
