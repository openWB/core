""" Modul, um die Daten vom Broker zu erhalten.
"""
from enum import Enum
import importlib
import logging
from pathlib import Path
from threading import Event
from typing import Any, Dict, Optional, Union
import re
import subprocess
import paho.mqtt.client as mqtt
from paho.mqtt.properties import Properties
from paho.mqtt.reasoncodes import ReasonCode

from control import bat_all, bat, counter, general, io_device, optional, pv, pv_all
from control.chargepoint import chargepoint
from control.chargepoint.chargepoint_all import AllChargepoints
from control.chargepoint.chargepoint_data import Log
from control.chargepoint.chargepoint_state_update import ChargepointStateUpdate
from control.chargepoint.chargepoint_template import CpTemplate, CpTemplateData
from control.consumer.consumer_data import Usage
from control.counter_all import counter_all
from control.consumer.consumer import Consumer
from control.consumer.consumer_all import AllConsumers
from control.ev.charge_template import ChargeTemplate, ChargeTemplateData
from control.ev import ev
from control.ev.ev_template import EvTemplate, EvTemplateData
from control.limiting_value import LoadmanagementLimit
from control.optional_data import Ocpp
from helpermodules import graph, system
from helpermodules.broker import BrokerClient
from helpermodules.constants import DEFAULT_COLORS
from helpermodules.messaging import MessageType, pub_system_message
from helpermodules.mosquitto_dynsec.role_handler import add_acl_role, remove_acl_role
from helpermodules.mosquitto_dynsec.user_handler import remove_display_user, create_display_user
from helpermodules.utils import ProcessingCounter
from helpermodules.utils.run_command import run_command
from helpermodules.utils.topic_parser import decode_payload, get_index, get_second_index
from helpermodules.pub import Pub
from dataclass_utils import asdict, dataclass_from_dict
from modules.common.abstract_device import AbstractDevice
from modules.common.abstract_vehicle import CalculatedSocState, GeneralVehicleConfig
from modules.common.component_type import ComponentType
from modules.common.configurable_backup_cloud import ConfigurableBackupCloud
from modules.common.configurable_forecast import ConfigurableForecastProvider
from modules.common.configurable_tariff import (ConfigurableBatPrice, ConfigurableCpPrice,
                                                ConfigurableFeedInPrice, ConfigurableFlexibleTariff,
                                                ConfigurableGridFee, ConfigurablePvPrice)
from modules.common.simcount.simcounter_state import SimCounterState
from modules.electricity_pricing.tariff_packages import tariff_module_path
from modules.internal_chargepoint_handler.internal_chargepoint_handler_config import (
    GlobalHandlerData, InternalChargepoint, RfidData)
from modules.vehicles.manual.config import ManualSoc
from modules.internal_chargepoint_handler.wallbox_socket_config import WallboxSocket

log = logging.getLogger(__name__)
mqtt_log = logging.getLogger("mqtt")


class SubData:
    """ Klasse, die die benötigten Topics abonniert, die Instanzen erstellt, wenn z.b. ein Modul neu konfiguriert
    wird, Instanzen löscht, wenn Module gelöscht werden, und die Werte in die Attribute der Instanzen schreibt.
    """

    # Instanzen
    cp_data: Dict[str, ChargepointStateUpdate] = {}
    cp_all_data = AllChargepoints()
    cp_template_data: Dict[str, CpTemplate] = {}
    pv_data: Dict[str, pv.Pv] = {}
    pv_all_data = pv_all.PvAll()
    ev_data: Dict[str, ev.Ev] = {}
    ev_template_data: Dict[str, EvTemplate] = {}
    ev_charge_template_data: Dict[str, ChargeTemplate] = {}
    counter_data: Dict[str, counter.Counter] = {}
    counter_all_data = counter_all.CounterAll()
    bat_all_data = bat_all.BatAll()
    bat_data: Dict[str, bat.Bat] = {}
    general_data = general.General()
    internal_chargepoint_data: Dict[str, Union[InternalChargepoint, GlobalHandlerData, RfidData]] = {
        "cp0": InternalChargepoint(),
        "cp1": InternalChargepoint(),
        "global_data": GlobalHandlerData(),
        "rfid_data": RfidData()}
    io_actions = io_device.IoActions()
    wallbox_socket_data = WallboxSocket()
    io_states: Dict[str, io_device.IoStates] = {}
    optional_data = optional.Optional()
    system_data = {"system": system.System()}
    graph_data = graph.Graph()
    consumer_data: Dict[str, Consumer] = {}
    consumer_all_data = AllConsumers()

    def __init__(self,
                 event_ev_template: Event,
                 event_cp_config: Event,
                 event_module_update_completed: Event,
                 event_copy_data: Event,
                 event_global_data_initialized: Event,
                 event_command_completed: Event,
                 event_subdata_initialized: Event,
                 event_vehicle_update_completed: Event,
                 event_start_internal_chargepoint: Event,
                 event_stop_internal_chargepoint: Event,
                 event_update_config_completed: Event,
                 event_update_soc: Event,
                 event_soc: Event,
                 event_jobs_running: Event,
                 event_modbus_server: Event,
                 event_restart_gpio: Event,):
        self.event_ev_template = event_ev_template
        self.event_cp_config = event_cp_config
        self.event_module_update_completed = event_module_update_completed
        self.event_copy_data = event_copy_data
        self.event_global_data_initialized = event_global_data_initialized
        self.event_command_completed = event_command_completed
        self.event_subdata_initialized = event_subdata_initialized
        self.event_vehicle_update_completed = event_vehicle_update_completed
        self.event_start_internal_chargepoint = event_start_internal_chargepoint
        self.event_stop_internal_chargepoint = event_stop_internal_chargepoint
        self.event_update_config_completed = event_update_config_completed
        self.event_update_soc = event_update_soc
        self.event_soc = event_soc
        self.event_jobs_running = event_jobs_running
        self.event_modbus_server = event_modbus_server
        self.event_restart_gpio = event_restart_gpio
        self.heartbeat = False
        # Immer wenn ein Subscribe hinzugefügt wird, wird der Zähler hinzugefügt und subdata_initialized gepublished.
        # Wenn subdata_initialized empfangen wird, wird der Zäheler runtergezählt. Erst wenn alle subdata_initialized
        # empfangen wurden, wurden auch die vorher subskribierten Topics empfangen und der Algorithmus kann starten.
        self.processing_counter = ProcessingCounter(self.event_subdata_initialized)

    def sub_topics(self):
        self.internal_broker_client = BrokerClient("mqttsub", self.on_connect, self.on_message)
        self.internal_broker_client.start_infinite_loop()

    def disconnect(self) -> None:
        self.internal_broker_client.disconnect()

    def on_connect(self,
                   client: mqtt.Client,
                   userdata: Any,
                   flags: mqtt.ConnectFlags,
                   reason_code: ReasonCode,
                   properties: Optional[Properties]) -> None:
        """ subscribe topics
        """
        client.subscribe([
            ("openWB/vehicle/set/#", 2),
            ("openWB/vehicle/template/#", 2),
            ("openWB/vehicle/+/+", 2),
            ("openWB/vehicle/+/get/#", 2),
            ("openWB/vehicle/+/soc_module/config", 2),
            ("openWB/vehicle/+/set/#", 2),
            ("openWB/chargepoint/#", 2),
            ("openWB/pv/#", 2),
            ("openWB/bat/#", 2),
            ("openWB/general/#", 2),
            ("openWB/graph/#", 2),
            ("openWB/internal_io/#", 2),
            ("openWB/optional/#", 2),
            ("openWB/counter/#", 2),
            ("openWB/consumer/get/#", 2),
            ("openWB/consumer/+/config", 2),
            ("openWB/consumer/+/extra_meter", 2),
            ("openWB/consumer/+/module", 2),
            ("openWB/consumer/+/usage", 2),
            ("openWB/consumer/+/get/#", 2),
            ("openWB/consumer/+/set/#", 2),
            ("openWB/consumer/+/control_parameter/#", 2),
            ("openWB/command/command_completed", 2),
            ("openWB/internal_chargepoint/#", 2),
            ("openWB/internal_socket/#", 2),
            # MQTT Bridge Topics vor "openWB/system/+" abonnieren, damit sie auch vor
            # "openWB/system/subdata_initialized" empfangen werden!
            ("openWB/system/mqtt/bridge/+", 2),
            ("openWB/system/mqtt/+", 2),
            # Nicht mit hash # abonnieren, damit nicht die Komponenten vor den Devices empfangen werden!
            ("openWB/system/+", 2),
            ("openWB/system/backup_cloud/#", 2),
            ("openWB/system/device/module_update_completed", 2),
            ("openWB/system/device/+/config", 2),
            ("openWB/system/io/#", 2),
            ("openWB/system/security/#", 2),
            ("openWB/LegacySmartHome/Status/wattnichtHaus", 2),
            ("openWB/io/#", 2),
        ])
        if not self.event_subdata_initialized.is_set():
            self.processing_counter.add_task()
            Pub().pub("openWB/system/subdata_initialized", True)

    def on_message(self, client: mqtt.Client, userdata, msg: mqtt.MQTTMessage):
        """ wait for incoming topics.
        """
        mqtt_log.debug("Topic: "+str(msg.topic) +
                       ", Payload: "+str(msg.payload.decode("utf-8")))
        self.heartbeat = True
        if "openWB/vehicle/template/charge_template/" in msg.topic:
            self.process_vehicle_charge_template_topic(
                self.ev_charge_template_data, msg)
        elif "openWB/vehicle/template/ev_template/" in msg.topic:
            self.process_vehicle_ev_template_topic(self.ev_template_data, msg)
        elif "openWB/vehicle/" in msg.topic:
            self.process_vehicle_topic(client, self.ev_data, msg)
        elif "openWB/chargepoint/template/" in msg.topic:
            self.process_chargepoint_template_topic(self.cp_template_data, msg)
        elif "openWB/chargepoint/" in msg.topic:
            self.process_chargepoint_topic(self.cp_data, msg)
        elif "openWB/pv/" in msg.topic:
            self.process_pv_topic(self.pv_data, msg)
        elif "openWB/bat/" in msg.topic:
            self.process_bat_topic(self.bat_data, msg)
        elif "openWB/general/" in msg.topic:
            self.process_general_topic(self.general_data, msg)
        elif "openWB/graph/" in msg.topic:
            self.process_graph_topic(self.graph_data, msg)
        elif "openWB/io/action" in msg.topic:
            self.process_io_topic(self.io_actions, msg)
        elif "openWB/io/states" in msg.topic or "openWB/internal_io/states" in msg.topic:
            self.process_io_topic(self.io_states, msg)
        elif "openWB/internal_chargepoint/" in msg.topic:
            self.process_internal_chargepoint_topic(client, self.internal_chargepoint_data, msg)
        elif "openWB/internal_socket/" in msg.topic:
            self.process_wallbox_socket_topic(msg)
        elif "openWB/optional/" in msg.topic:
            self.process_optional_topic(self.optional_data, msg)
        elif "openWB/counter/" in msg.topic:
            self.process_counter_topic(self.counter_data, msg)
        elif "openWB/system/" in msg.topic:
            self.process_system_topic(client, self.system_data, msg)
        elif "openWB/LegacySmartHome/" in msg.topic:
            self.process_legacy_smarthome_topic(client, self.counter_all_data, msg)
        elif "openWB/command/command_completed" == msg.topic:
            self.event_command_completed.set()
        elif "openWB/consumer/" in msg.topic:
            self.process_consumer_topic(client, self.consumer_data, msg)
        else:
            log.warning("unknown subdata-topic: "+str(msg.topic))

    def set_json_payload(self, dict: Dict, msg: mqtt.MQTTMessage) -> None:
        """ dekodiert das JSON-Objekt und setzt diesen für den Value in das übergebene Dictionary, als Key wird der
        Name nach dem letzten / verwendet.

        Parameter
        ----------
        dict : dictionary
            Dictionary, in dem der Wert abgelegt wird
        msg :
            enthält den Payload als json-Objekt
        """
        try:
            regex = re.search("/([a-z,A-Z,0-9,_]+)(?!.*/)", msg.topic)
            if regex is None:
                raise Exception(f"Couldn't find key-name in {msg.topic}")
            key = regex.group(1)
            if msg.payload:
                dict[key] = decode_payload(msg.payload)
            else:
                if key in dict:
                    dict.pop(key)
        except Exception:
            log.exception("Fehler im subdata-Modul")

    def set_json_payload_class(self, class_obj: Dict, msg: mqtt.MQTTMessage):
        """ dekodiert das JSON-Objekt und setzt diesen für den Value in das übergebene Dictionary, als Key wird der
        Name nach dem letzten / verwendet.

        Parameter
        ----------
        class_obj : dictionary
            Dictionary, in dem der Wert abgelegt wird
        msg :
            enthält den Payload als json-Objekt
        """
        try:
            regex = re.search("/([a-z,A-Z,0-9,_]+)(?!.*/)", msg.topic)
            if regex:
                key = regex.group(1)
                if msg.payload:
                    payload = decode_payload(msg.payload)
                    if isinstance(payload, Dict):
                        for key, value in payload.items():
                            current_value = getattr(class_obj, key, None)
                            if isinstance(current_value, Enum):
                                value = type(current_value)(value)
                            setattr(class_obj, key, value)
                    elif isinstance(getattr(class_obj, key, None), Enum):
                        setattr(class_obj, key, type(getattr(class_obj, key))(payload))
                    else:
                        setattr(class_obj, key, decode_payload(msg.payload))
                else:
                    if isinstance(class_obj, Dict):
                        if key in class_obj:
                            class_obj.pop(key)
                    else:
                        log.error("Elemente können nur aus Dictionaries entfernt werden, nicht aus Klassen.")
            else:
                raise Exception(f"Key konnte nicht aus Topic {msg.topic} ermittelt werden.")
        except AttributeError:
            pass
            # manche Topics werden nicht in einem Attribut gespeichert
        except Exception:
            log.exception("Fehler im subdata-Modul")

    def process_vehicle_topic(self, client: mqtt.Client, var: Dict[str, ev.Ev], msg: mqtt.MQTTMessage):
        """ Handler für die EV-Topics

        Parameter
        ----------
        var : Dictionary
            enthält aktuelle Daten
        msg :
            enthält Topic und Payload
        """
        try:
            if "openWB/vehicle/set/vehicle_update_completed" in msg.topic:
                self.event_vehicle_update_completed.set()
            elif re.search("/vehicle/[0-9]+/", msg.topic) is not None:
                index = get_index(msg.topic)
                if decode_payload(msg.payload) == "":
                    if re.search("/vehicle/[0-9]+/soc_module/config$", msg.topic) is not None:
                        var["ev"+index].soc_module = None
                        if self.system_data["system"].data["security"]["user_management_active"]:
                            remove_acl_role("vehicle-<id>-write-access", int(index))
                    elif re.search("/vehicle/[0-9]+/get", msg.topic) is not None:
                        self.set_json_payload_class(var["ev"+index].data.get, msg)
                    else:
                        if "ev"+index in var:
                            var.pop("ev"+index)
                else:
                    if "ev"+index not in var:
                        var["ev"+index] = ev.Ev(int(index))
                    if re.search("/vehicle/[0-9]+/get", msg.topic) is not None:
                        self.set_json_payload_class(var["ev"+index].data.get, msg)
                        if (re.search("/vehicle/[0-9]+/get/force_soc_update", msg.topic) is not None and
                                decode_payload(msg.payload)):
                            self.event_update_soc.set()
                    elif re.search("/vehicle/[0-9]+/set", msg.topic) is not None:
                        self.set_json_payload_class(var["ev"+index].data.set, msg)
                    elif re.search("/vehicle/[0-9]+/soc_module/general_config", msg.topic) is not None:
                        var["ev"+index].soc_module.general_config = dataclass_from_dict(
                            GeneralVehicleConfig, decode_payload(msg.payload))
                    elif re.search("/vehicle/[0-9]+/soc_module/calculated_soc_state", msg.topic) is not None:
                        calculated_soc_state = dataclass_from_dict(CalculatedSocState, decode_payload(msg.payload))
                        if var["ev"+index].soc_module is not None:
                            if isinstance(var["ev"+index].soc_module.vehicle_config, ManualSoc):
                                if (calculated_soc_state.manual_soc and calculated_soc_state.manual_soc !=
                                        var["ev"+index].soc_module.calculated_soc_state.manual_soc):
                                    Pub().pub(f"openWB/vehicle/{index}/get/force_soc_update", True)
                            var["ev"+index].soc_module.calculated_soc_state = calculated_soc_state
                    elif re.search("/vehicle/[0-9]+/soc_module/config$", msg.topic) is not None:
                        config = decode_payload(msg.payload)
                        if config["type"] is None:
                            var["ev"+index].soc_module = None
                        else:
                            mod = importlib.import_module(".vehicles."+config["type"]+".soc", "modules")
                            config = dataclass_from_dict(mod.device_descriptor.configuration_factory, config)
                            var["ev"+index].soc_module = mod.create_vehicle(config, index)
                            client.subscribe(f"openWB/vehicle/{index}/soc_module/calculated_soc_state", 2)
                            client.subscribe(f"openWB/vehicle/{index}/soc_module/general_config", 2)
                            if self.system_data["system"].data["security"]["user_management_active"]:
                                if config.type == "mqtt":
                                    add_acl_role("vehicle-<id>-write-access", int(index))
                                else:
                                    remove_acl_role("vehicle-<id>-write-access", int(index))
                            if not self.event_subdata_initialized.is_set():
                                self.processing_counter.add_task()
                                Pub().pub("openWB/system/subdata_initialized", True)
                        self.event_soc.set()
                    else:
                        # temporäres ChargeTemplate aktualisieren, wenn dem Fahrzeug ein anderes Ladeprofil zugeordnet
                        # wird
                        self.set_json_payload_class(var["ev"+index].data, msg)
                        if re.search("/vehicle/[0-9]+/charge_template$", msg.topic) is not None:
                            charge_template_id = int(decode_payload(msg.payload))
                            if var["ev"+index].data.charge_template != charge_template_id:
                                ev_id = get_index(msg.topic)
                                for cp in self.cp_data.values():
                                    if (cp.chargepoint.data.set.charging_ev == ev_id or
                                            cp.chargepoint.data.config.ev == ev_id):
                                        cp.chargepoint.update_charge_template(
                                            self.ev_charge_template_data[f"ct{charge_template_id}"])
        except Exception:
            log.exception("Fehler im subdata-Modul")

    def process_vehicle_charge_template_topic(self, var: Dict[str, ChargeTemplate], msg: mqtt.MQTTMessage):
        """ Handler für die EV-Topics

        Parameter
        ----------
        var : Dictionary
            enthält aktuelle Daten
        msg :
            enthält Topic und Payload
        """
        try:
            index = get_index(msg.topic)
            if re.search("/vehicle/template/charge_template/[0-9]+$", msg.topic) is not None:
                if decode_payload(msg.payload) == "":
                    if "ct"+index in var:
                        var.pop("ct"+index)
                if "ct"+index not in var:
                    var["ct"+index] = ChargeTemplate()
                new_charge_template = dataclass_from_dict(ChargeTemplateData, decode_payload(msg.payload))
                template_changed = new_charge_template != var["ct"+index].data
                var["ct"+index].data = new_charge_template
                if template_changed and self.general_data.data.temporary_charge_templates_active:
                    # Temporäres ChargeTemplate aktualisieren, wenn persistentes geändert wird
                    for vehicle in self.ev_data.values():
                        if vehicle.data.charge_template == int(index):
                            for cp in self.cp_data.values():
                                if cp.chargepoint.data.config.ev == vehicle.num:
                                    # UI sendet immer alle Topics, auch nicht geänderte. Damit die temporären Topics
                                    # nicht mehrfach gepbulished werden, muss das publishen der temporären Topics 1:1
                                    # erfolgen.
                                    if re.search("/vehicle/template/charge_template/[0-9]+$", msg.topic) is not None:
                                        if decode_payload(msg.payload) == "":
                                            Pub().pub(
                                                f"openWB/chargepoint/{cp.chargepoint.num}/set/charge_template", "")
                                        else:
                                            cp.chargepoint.update_charge_template(var["ct"+index])
        except Exception:
            log.exception("Fehler im subdata-Modul")

    def process_vehicle_ev_template_topic(self, var: Dict[str, EvTemplate], msg: mqtt.MQTTMessage):
        """ Handler für die EV-Topics

        Parameter
        ----------
        var : Dictionary
            enthält aktuelle Daten
        msg :
            enthält Topic und Payload
        """
        try:
            index = get_index(msg.topic)
            if re.search("/vehicle/template/ev_template/[0-9]+$", msg.topic) is not None:
                if decode_payload(msg.payload) == "":
                    if "et"+index in var:
                        var.pop("et"+index)
                else:
                    if "et"+index not in var:
                        var["et"+index] = EvTemplate()
                    var["et" + index].data = dataclass_from_dict(EvTemplateData, decode_payload(msg.payload))
                    self.event_ev_template.set()
        except Exception:
            log.exception("Fehler im subdata-Modul")

    def process_chargepoint_topic(self, var: Dict[str, chargepoint.Chargepoint], msg: mqtt.MQTTMessage):
        """ Handler für die Ladepunkt-Topics

        Parameter
        ----------
        var : Dictionary
            enthält aktuelle Daten
        msg :
            enthält Topic und Payload
        """
        try:
            if re.search("/chargepoint/[0-9]+/", msg.topic) is not None:
                index = get_index(msg.topic)
                if decode_payload(msg.payload) == "":
                    if re.search("/chargepoint/[0-9]+/config", msg.topic) is not None:
                        log.debug("Stop des Handlers für den internen Ladepunkt.")
                        self.event_stop_internal_chargepoint.set()
                        if "cp"+index in var:
                            var.pop("cp"+index)
                            self.set_internal_chargepoint_configured()
                else:
                    if "cp"+index not in var:
                        var["cp"+index] = ChargepointStateUpdate(
                            int(index),
                            self.event_copy_data,
                            self.event_global_data_initialized,
                            self.cp_template_data,
                            self.ev_data,
                            self.ev_charge_template_data,
                            self.ev_template_data)
                    if re.search("/chargepoint/[0-9]+/set/", msg.topic) is not None:
                        if re.search("/chargepoint/[0-9]+/set/log$", msg.topic) is not None:
                            var["cp"+index].chargepoint.data.set.log = dataclass_from_dict(
                                Log, decode_payload(msg.payload))
                        elif "charge_template" in msg.topic:
                            var["cp"+index].chargepoint.data.set.charge_template = ChargeTemplate()
                            var["cp"+index].chargepoint.data.set.charge_template.data = dataclass_from_dict(
                                ChargeTemplateData, decode_payload(msg.payload))
                        else:
                            self.set_json_payload_class(var["cp"+index].chargepoint.data.set, msg)
                    elif re.search("/chargepoint/[0-9]+/get/", msg.topic) is not None:
                        if re.search("/chargepoint/[0-9]+/get/connected_vehicle/config", msg.topic) is not None:
                            self.set_json_payload_class(
                                var["cp"+index].chargepoint.data.get.connected_vehicle.config, msg)
                        elif re.search("/chargepoint/[0-9]+/get/connected_vehicle/info", msg.topic) is not None:
                            self.set_json_payload_class(
                                var["cp"+index].chargepoint.data.get.connected_vehicle.info, msg)
                        elif re.search("/chargepoint/[0-9]+/get/connected_vehicle/soc", msg.topic) is not None:
                            self.set_json_payload_class(var["cp"+index].chargepoint.data.get.connected_vehicle.soc, msg)
                        elif re.search("/chargepoint/[0-9]+/get/ocpp/config$", msg.topic) is not None:
                            self.set_json_payload_class(
                                var["cp"+index].chargepoint.data.get.ocpp.config, msg)
                        elif msg.topic.endswith("/get/ocpp/last_connection_settings"):
                            var["cp"+index].chargepoint.data.get.ocpp.last_connection_settings = (
                                decode_payload(msg.payload))
                        elif re.search("/chargepoint/[0-9]+/get/ocpp/", msg.topic) is not None:
                            self.set_json_payload_class(var["cp"+index].chargepoint.data.get.ocpp, msg)
                        elif (re.search("/chargepoint/[0-9]+/get/soc$", msg.topic) is not None and
                              decode_payload(msg.payload) != var["cp"+index].chargepoint.data.get.soc):
                            Pub().pub(f'openWB/set/vehicle/{var["cp"+index].chargepoint.data.config.ev}'
                                      '/get/force_soc_update', True)
                            self.set_json_payload_class(var["cp"+index].chargepoint.data.get, msg)
                        elif (re.search("/chargepoint/[0-9]+/get/error_timestamp$", msg.topic) is not None and
                              hasattr(var[f"cp{index}"].chargepoint.chargepoint_module, "client_error_context")):
                            var["cp" +
                                index].chargepoint.chargepoint_module.client_error_context.error_timestamp = (
                                decode_payload(msg.payload)
                            )
                            self.set_json_payload_class(var["cp"+index].chargepoint.data.get, msg)
                        elif re.search("/chargepoint/[0-9]+/get/simulation$", msg.topic) is not None:
                            var["cp"+index].chargepoint.chargepoint_module.sim_counter.data = dataclass_from_dict(
                                SimCounterState,
                                decode_payload(msg.payload))
                        else:
                            self.set_json_payload_class(var["cp"+index].chargepoint.data.get, msg)
                    elif re.search("/chargepoint/[0-9]+/config$", msg.topic) is not None:
                        self.process_chargepoint_config_topic(var, msg)
                    elif re.search("/chargepoint/[0-9]+/control_parameter/", msg.topic) is not None:
                        if re.search("/chargepoint/[0-9]+/control_parameter/limit", msg.topic) is not None:
                            payload = decode_payload(msg.payload)
                            var["cp"+index].chargepoint.data.control_parameter.limit = dataclass_from_dict(
                                LoadmanagementLimit, payload)
                        else:
                            self.set_json_payload_class(var["cp"+index].chargepoint.data.control_parameter, msg)
            elif re.search("/chargepoint/get/", msg.topic) is not None:
                self.set_json_payload_class(self.cp_all_data.data.get, msg)
        except Exception:
            log.exception("Fehler im subdata-Modul")

    def process_chargepoint_config_topic(self, var: Dict[str, chargepoint.CpTemplate], msg: mqtt.MQTTMessage):
        index = get_index(msg.topic)
        payload = decode_payload(msg.payload)
        if (payload["type"] == "external_openwb"):
            old_ip = var["cp"+index].chargepoint.data.config.configuration.get("ip_address", None)
        if (var["cp"+index].chargepoint.chargepoint_module is None or
                payload["configuration"] != asdict(var["cp"+index
                                                       ].chargepoint.chargepoint_module.config.configuration)):
            mod = importlib.import_module(
                ".chargepoints."+payload["type"]+".chargepoint_module", "modules")
            config = dataclass_from_dict(mod.chargepoint_descriptor.configuration_factory, payload)
            var["cp"+index].chargepoint.chargepoint_module = mod.ChargepointModule(config)
            self.set_internal_chargepoint_configured()
        if (payload["type"] == "internal_openwb" and
                payload["configuration"]["mode"] != var["cp"+index].chargepoint.data.config.configuration.get("mode")):
            log.debug("Neustart des Handlers für den internen Ladepunkt.")
            self.event_stop_internal_chargepoint.set()
            self.event_start_internal_chargepoint.set()
        if (payload["type"] == "external_openwb"):
            new_ip = payload["configuration"].get("ip_address", None)
            if self.system_data["system"].data["security"]["user_management_active"] and old_ip != new_ip:
                log.debug(f"IP of chargepoint {index} changed, modifying display user")
                if old_ip is not None:
                    # check if ip is used in other charge points, if not remove display user
                    for cp in var:
                        if (
                            var[cp].chargepoint.data.config.configuration.get("ip_address", None) == old_ip
                            and var[cp].chargepoint.num != int(index)
                        ):
                            log.info(f"Old IP {old_ip} is still used by {cp}, not removing display user")
                            break
                    else:
                        remove_display_user(old_ip)
                if new_ip is not None:
                    create_display_user(new_ip)
        self.set_json_payload_class(var["cp"+index].chargepoint.data.config, msg)
        self.event_cp_config.set()

    def process_chargepoint_template_topic(self, var: Dict[str, chargepoint.CpTemplate], msg: mqtt.MQTTMessage):
        """ Handler für die Ladepunkt-Topics

        Parameter
        ----------
        var : Dictionary
            enthält aktuelle Daten
        msg :
            enthält Topic und Payload
        """
        try:
            index = get_index(msg.topic)
            payload = decode_payload(msg.payload)
            if payload == "":
                var.pop("cpt"+index)
            else:
                if "cpt"+index not in var:
                    var["cpt"+index] = CpTemplate()
                var["cpt"+index].data = dataclass_from_dict(CpTemplateData, payload)
        except Exception:
            log.exception("Fehler im subdata-Modul")

    def process_pv_topic(self, var: Dict[str, pv.Pv], msg: mqtt.MQTTMessage):
        """ Handler für die PV-Topics

        Parameter
        ----------
        var : Dictionary
            enthält aktuelle Daten
        msg :
            enthält Topic und Payload
        """
        try:
            if re.search("/pv/[0-9]+/", msg.topic) is not None:
                index = get_index(msg.topic)
                if decode_payload(msg.payload) == "":
                    if "pv"+index in var:
                        var.pop("pv"+index)
                else:
                    if "pv"+index not in var:
                        var["pv"+index] = pv.Pv(int(index))
                    if re.search("/pv/[0-9]+/config/", msg.topic) is not None:
                        self.set_json_payload_class(var["pv"+index].data.config, msg)
                    elif re.search("/pv/[0-9]+/get/", msg.topic) is not None:
                        self.set_json_payload_class(var["pv"+index].data.get, msg)
                    elif re.search("/pv/[0-9]+/set/", msg.topic) is not None:
                        self.set_json_payload_class(var["pv"+index].data.set, msg)
            elif re.search("/pv/", msg.topic) is not None:
                if re.search("/pv/config/", msg.topic) is not None:
                    self.set_json_payload_class(self.pv_all_data.data.config, msg)
                elif re.search("/pv/get/", msg.topic) is not None:
                    self.set_json_payload_class(self.pv_all_data.data.get, msg)
                elif re.search("/pv/set/", msg.topic) is not None:
                    self.set_json_payload_class(self.pv_all_data.data.set, msg)
        except Exception:
            log.exception("Fehler im subdata-Modul")

    def process_bat_topic(self, var: Dict[str, bat.Bat], msg: mqtt.MQTTMessage):
        """ Handler für die Hausspeicher-Hardware_Topics

        Parameter
        ----------
        var : Dictionary
            enthält aktuelle Daten
        msg :
            enthält Topic und Payload
        """
        try:
            if re.search("/bat/[0-9]+/", msg.topic) is not None:
                index = get_index(msg.topic)
                if decode_payload(msg.payload) == "":
                    if "bat"+index in var:
                        var.pop("bat"+index)
                else:
                    if "bat"+index not in var:
                        var["bat"+index] = bat.Bat(int(index))
                    if re.search("/bat/[0-9]+/config$", msg.topic) is not None:
                        self.set_json_payload(var["bat"+index].data, msg)
                    elif re.search("/bat/[0-9]+/config/", msg.topic) is not None:
                        self.set_json_payload_class(var["bat"+index].data.config, msg)
                    elif re.search("/bat/[0-9]+/get/", msg.topic) is not None:
                        self.set_json_payload_class(var["bat"+index].data.get, msg)
                    elif re.search("/bat/[0-9]+/set/", msg.topic) is not None:
                        self.set_json_payload_class(var["bat"+index].data.set, msg)
            elif re.search("/bat/", msg.topic) is not None:
                if re.search("/bat/get/", msg.topic) is not None:
                    self.set_json_payload_class(self.bat_all_data.data.get, msg)
                elif re.search("/bat/set/", msg.topic) is not None:
                    self.set_json_payload_class(self.bat_all_data.data.set, msg)
                elif re.search("/bat/config/", msg.topic) is not None:
                    self.set_json_payload_class(self.bat_all_data.data.config, msg)
        except Exception:
            log.exception("Fehler im subdata-Modul")

    def process_general_topic(self, var: general.General, msg: mqtt.MQTTMessage):
        """ Handler für die Allgemeinen-Topics

        Parameter
        ----------
        var : Dictionary
            enthält aktuelle Daten
        msg :
            enthält Topic und Payload
        """
        try:
            if re.search("/general/", msg.topic) is not None:
                if re.search("/general/prices/", msg.topic) is not None:
                    self.set_json_payload_class(var.data.prices, msg)
                elif re.search("/general/chargemode_config/", msg.topic) is not None:
                    if re.search("/general/chargemode_config/surplus/consumer", msg.topic) is not None:
                        self.set_json_payload_class(var.data.chargemode_config.surplus.consumer, msg)
                    elif re.search("/general/chargemode_config/surplus/vehicle", msg.topic) is not None:
                        self.set_json_payload_class(var.data.chargemode_config.surplus.vehicle, msg)
                    elif re.search("/general/chargemode_config/surplus/", msg.topic) is not None:
                        self.set_json_payload_class(var.data.chargemode_config.surplus, msg)
                    elif re.search("/general/chargemode_config/bat/", msg.topic) is not None:
                        self.set_json_payload_class(var.data.chargemode_config.bat, msg)
                    else:
                        self.set_json_payload_class(var.data.chargemode_config, msg)
                elif "openWB/general/extern" == msg.topic:
                    if decode_payload(msg.payload) is False:
                        self.event_jobs_running.set()
                    else:
                        # 5 Min Handler bis auf Heartbeat, Cleanup, ... beenden
                        self.event_jobs_running.clear()
                    self.set_json_payload_class(var.data, msg)
                    run_command([
                        str(Path(__file__).resolve().parents[2] / "runs" / "setup_network.sh")
                    ], process_exception=True)
                elif "openWB/general/modbus_control" == msg.topic:
                    if decode_payload(msg.payload) and self.general_data.data.extern:
                        self.event_modbus_server.set()
                elif "openWB/general/http_api" == msg.topic:
                    if (
                        self.event_subdata_initialized.is_set() and
                        self.general_data.data.http_api != decode_payload(msg.payload)
                    ):
                        pub_system_message(
                            msg.payload,
                            "Bitte die openWB <a href=\"/openWB/web/settings/#/System/SystemConfiguration\">"
                            "neu starten</a>, damit die Änderungen an der HTTP-API wirksam werden.",
                            MessageType.SUCCESS
                        )
                    self.set_json_payload_class(var.data, msg)
                elif "openWB/general/allow_unencrypted_access" == msg.topic:
                    allow_unencrypted_access = decode_payload(msg.payload)
                    if (
                        self.event_subdata_initialized.is_set() and
                        self.general_data.data.allow_unencrypted_access != allow_unencrypted_access
                    ):
                        log.warning("Änderung der Einstellung 'allow_unencrypted_access' erkannt. "
                                    "Konfiguration von Apache2 und Mosquitto wird beim nächsten Neustart angepasst.")
                        pub_system_message(
                            msg.payload,
                            f"Unsichere Verbindungen wurden {'' if allow_unencrypted_access else 'de'}aktiviert.<br />"
                            "Bitte die openWB <a href=\"/openWB/web/settings/#/System/SystemConfiguration\">"
                            "neu starten</a>, damit die Änderungen wirksam werden.",
                            MessageType.WARNING
                        )
                    self.set_json_payload_class(var.data, msg)
                else:
                    self.set_json_payload_class(var.data, msg)
        except Exception:
            log.exception("Fehler im subdata-Modul")

    def process_io_topic(self, var: Dict[str, Union[io_device.IoActions, io_device.IoStates]], msg: mqtt.MQTTMessage):
        """ Handler für die IO-Topics

        Parameter
        ----------
        var : Dictionary
            enthält aktuelle Daten
        msg :
            enthält Topic und Payload
        """
        try:
            if (re.search("/io/states/", msg.topic) is not None or
                    re.search("/internal_io/states/", msg.topic) is not None):
                if re.search("/io/states/[0-9]+/", msg.topic) is not None:
                    index = get_index(msg.topic)
                    key = "io_states"+index
                else:
                    index = "internal"
                    key = "internal_io_states"

                payload = decode_payload(msg.payload)
                if payload == "":
                    if key in var:
                        var.pop(key)
                else:
                    if key not in var:
                        var[key] = io_device.IoStates(index)
                if (re.search("/io/states/[0-9]+/get", msg.topic) is not None or
                        re.search("/internal_io/states/get", msg.topic) is not None):
                    # Sonst werden Dicts als Payload verwendet, aber es wird alles in ein eigenes Attribut gespeichert
                    # Typ ist hier auch kein typing.Dict, sondern ein generisches Dict[str, bool]
                    setattr(var[key].data.get, msg.topic.split("/")[-1], payload)
                elif (re.search("/io/states/[0-9]+/set", msg.topic) is not None or
                        re.search("/internal_io/states/set", msg.topic) is not None):
                    # Sonst werden Dicts als Payload verwendet, aber es wird alles in ein eigenes Attribut gespeichert
                    # Typ ist hier auch kein typing.Dict, sondern ein generisches Dict[str, bool]
                    setattr(var[key].data.set, msg.topic.split("/")[-1], payload)
                else:
                    self.set_json_payload_class(var[key].data, msg)
            elif "io/action" in msg.topic:
                if re.search("/io/action/[0-9]+/config", msg.topic) is not None:
                    index = get_index(msg.topic)
                    payload = decode_payload(msg.payload)
                    if payload == "":
                        if f"io_action{index}" in var.actions:
                            var.actions.pop(f"io_action{index}")
                    else:
                        mod = importlib.import_module(
                            f".io_actions.{payload['group']}.{payload['type']}.api", "modules")
                        config = dataclass_from_dict(mod.device_descriptor.configuration_factory, payload)
                        var.actions[f"io_action{index}"] = mod.create_action(
                            config, self.system_data[f"io{config.configuration.io_device}"].config.type)
                elif re.search("/io/action/[0-9]+/timestamp", msg.topic) is not None:
                    index = get_index(msg.topic)
                    self.set_json_payload_class(var.actions[f"io_action{index}"], msg)
        except Exception:
            log.exception("Fehler im subdata-Modul")

    def process_optional_topic(self, var: optional.Optional, msg: mqtt.MQTTMessage):
        """ Handler für die Optionalen-Topics

        Parameter
        ----------
        var : Dictionary
            enthält aktuelle Daten
        msg :
            enthält Topic und Payload
        """
        try:
            if re.search("/optional/", msg.topic) is not None:
                if re.search("/optional/led/", msg.topic) is not None:
                    self.set_json_payload_class(var.data.led, msg)
                elif re.search("/optional/rfid/tags/", msg.topic) is not None:
                    # ID-Tag-Namen werden nur von der UI verwendet und nicht im Regelmodul gehalten
                    pass
                elif re.search("/optional/rfid/", msg.topic) is not None:
                    self.set_json_payload_class(var.data.rfid, msg)
                elif re.search("/optional/ocpp/config", msg.topic) is not None:
                    self.set_json_payload_class(var.data.ocpp.config, msg)
                elif re.search("/optional/ocpp/", msg.topic) is not None:
                    self.set_json_payload_class(var.data.ocpp, msg)
                elif re.search("/optional/int_display/", msg.topic) is not None:
                    self.set_json_payload_class(var.data.int_display, msg)
                    action = msg.topic.split("/")[-1]
                    if action == "standby":
                        run_command([
                            str(Path(__file__).resolve().parents[2] / "runs" / "display" / "update_standby.sh")
                        ], process_exception=True)
                    elif action == "active":
                        run_command([
                            str(Path(__file__).resolve().parents[2] / "runs" / "display" / "update_state.sh")
                        ], process_exception=True)
                    elif action == "rotation":
                        run_command([
                            str(Path(__file__).resolve().parents[2] / "runs" / "display" / "update_rotation.sh")
                        ], process_exception=True)
                    elif action == "detected":
                        run_command([
                            str(Path(__file__).resolve().parents[2] / "runs" / "display" / "update_state.sh")
                        ], process_exception=True)
                    elif action == "theme":
                        run_command([
                            str(Path(__file__).resolve().parents[2] / "runs" / "display" / "update_autostart.sh"), "1"
                        ], process_exception=True)
                elif re.search("/optional/ep/(flexible_tariff|grid_fee)/", msg.topic) is not None:
                    if re.search("/optional/ep/flexible_tariff/provider$", msg.topic) is not None:
                        config_dict = decode_payload(msg.payload)
                        if config_dict["type"] is None:
                            var.flexible_tariff_module = None
                        else:
                            mod = importlib.import_module(tariff_module_path(config_dict["type"]), "modules")
                            config = dataclass_from_dict(mod.device_descriptor.configuration_factory, config_dict)
                            var.flexible_tariff_module = ConfigurableFlexibleTariff(
                                config, mod.create_electricity_tariff)
                    elif re.search("/optional/ep/flexible_tariff/get/prices", msg.topic) is not None:
                        var.data.electricity_pricing.flexible_tariff.get.prices = decode_payload(msg.payload)
                    elif re.search("/optional/ep/flexible_tariff/get/", msg.topic) is not None:
                        self.set_json_payload_class(var.data.electricity_pricing.flexible_tariff.get, msg)
                    elif re.search("/optional/ep/grid_fee/provider$", msg.topic) is not None:
                        config_dict = decode_payload(msg.payload)
                        if config_dict["type"] is None:
                            var.grid_fee_module = None
                        else:
                            mod = importlib.import_module(
                                f".electricity_pricing.grid_fees.{config_dict['type']}.tariff", "modules")
                            config = dataclass_from_dict(mod.device_descriptor.configuration_factory, config_dict)
                            var.grid_fee_module = ConfigurableGridFee(config, mod.create_electricity_tariff)
                    elif re.search("/optional/ep/grid_fee/get/prices", msg.topic) is not None:
                        var.data.electricity_pricing.grid_fee.get.prices = decode_payload(msg.payload)
                    elif re.search("/optional/ep/grid_fee/get/", msg.topic) is not None:
                        self.set_json_payload_class(var.data.electricity_pricing.grid_fee.get, msg)
                elif re.search("/optional/ep/(pv_price|bat_price|feed_in_price|cp_price)/", msg.topic) is not None:
                    source = re.search("/optional/ep/(pv_price|bat_price|feed_in_price|cp_price)/", msg.topic).group(1)
                    source_data = getattr(var.data.electricity_pricing, source)
                    if re.search(f"/optional/ep/{source}/provider$", msg.topic) is not None:
                        config_dict = decode_payload(msg.payload)
                        if config_dict["type"] is None:
                            setattr(var, f"{source}_module", None)
                        else:
                            mod = importlib.import_module(
                                f".electricity_pricing.{source}s.{config_dict['type']}.tariff", "modules")
                            config = dataclass_from_dict(mod.device_descriptor.configuration_factory, config_dict)
                            configurable = {"pv_price": ConfigurablePvPrice,
                                            "bat_price": ConfigurableBatPrice,
                                            "feed_in_price": ConfigurableFeedInPrice,
                                            "cp_price": ConfigurableCpPrice}[source]
                            setattr(var, f"{source}_module", configurable(config, mod.create_electricity_tariff))
                    elif re.search(f"/optional/ep/{source}/get/prices", msg.topic) is not None:
                        source_data.get.prices = decode_payload(msg.payload)
                    elif re.search(f"/optional/ep/{source}/get/", msg.topic) is not None:
                        self.set_json_payload_class(source_data.get, msg)
                elif re.search("/optional/ep/get/prices", msg.topic) is not None:
                    var.data.electricity_pricing.get.prices = decode_payload(msg.payload)
                elif re.search("/optional/ep/get/", msg.topic) is not None:
                    self.set_json_payload_class(var.data.electricity_pricing.get, msg)
                elif re.search("/optional/ep/", msg.topic) is not None:
                    self.set_json_payload_class(var.data.electricity_pricing, msg)
                elif re.search("/optional/forecast/provider$", msg.topic) is not None:
                    config_dict = decode_payload(msg.payload)
                    if not isinstance(config_dict, dict) or config_dict.get("type") is None:
                        # Ignore during startup to avoid stale retained null payloads clearing a valid provider.
                        if self.event_subdata_initialized.is_set():
                            if var.forecast_module is not None or var.data.forecast.provider is not None:
                                var.data.forecast.provider = None
                                var.forecast_module = None
                    else:
                        var.data.forecast.provider = config_dict
                        mod = importlib.import_module(
                            f".forecast.{config_dict['type']}.forecast", "modules")
                        config = dataclass_from_dict(mod.device_descriptor.configuration_factory, config_dict)
                        # Compare parsed config (unknown fields stripped) to avoid re-init on every retained update.
                        current_config = asdict(var.forecast_module.config) if var.forecast_module is not None else None
                        if current_config != asdict(config):
                            var.forecast_module = ConfigurableForecastProvider(config, mod.create_forecast)
                elif re.search("/optional/forecast/get/values$", msg.topic) is not None:
                    var.data.forecast.get.values = decode_payload(msg.payload)
                elif re.search("/optional/forecast/get/today_values$", msg.topic) is not None:
                    var.data.forecast.get.today_values = decode_payload(msg.payload)
                elif re.search("/optional/forecast/get/tomorrow_values$", msg.topic) is not None:
                    var.data.forecast.get.tomorrow_values = decode_payload(msg.payload)
                elif re.search("/optional/forecast/get/daily_kwh$", msg.topic) is not None:
                    var.data.forecast.get.daily_kwh = decode_payload(msg.payload)
                elif re.search("/optional/forecast/get/", msg.topic) is not None:
                    self.set_json_payload_class(var.data.forecast.get, msg)
                elif re.search("/optional/forecast/", msg.topic) is not None:
                    self.set_json_payload_class(var.data.forecast, msg)
                elif "module_update_completed" in msg.topic:
                    self.event_module_update_completed.set()
                elif re.search("/optional/ocpp/", msg.topic) is not None:
                    config_dict = decode_payload(msg.payload)
                    var.data.ocpp = dataclass_from_dict(Ocpp, config_dict)
                elif re.search("/optional/monitoring/", msg.topic) is not None:
                    # do not reconfigure monitoring if topic is received on startup
                    if self.event_subdata_initialized.is_set():
                        config = decode_payload(msg.payload)
                        if config["type"] is None:
                            var.monitoring_stop()
                            var.monitoring_module = None
                        else:
                            mod = importlib.import_module(f".monitoring.{config['type']}.api", "modules")
                            config = dataclass_from_dict(mod.device_descriptor.configuration_factory, config)
                            var.monitoring_module = mod.create_monitoring(config)
                            var.monitoring_start()
                    else:
                        log.debug("skipping monitoring config on startup")
                else:
                    self.set_json_payload_class(var.data, msg)
        except Exception:
            log.exception("Fehler im subdata-Modul")

    def process_counter_topic(self, var: Dict[str, counter.Counter], msg: mqtt.MQTTMessage):
        """ Handler für die Zähler-Topics

        Parameter
        ----------
        var : Dictionary
            enthält aktuelle Daten
        msg :
            enthält Topic und Payload
        """

        def get_component_obj_by_id(id: int) -> Optional[Any]:
            for item in self.system_data.values():
                if isinstance(item, AbstractDevice):
                    for component in item.components.values():
                        if component.component_config.id == id:
                            return component
            else:
                log.error(f"Element {id} konnte keiner Komponente zugeordnet werden.")
                return None

        def get_device_id_by_component_id(id: int) -> Optional[int]:
            for item in self.system_data.values():
                if isinstance(item, AbstractDevice):
                    for comp in item.components.values():
                        if comp.component_config.id == id:
                            return item.device_config.id
            else:
                log.error(f"Element {id} konnte keinem Gerät zugeordnet werden.")
                return None

        try:
            if re.search("/counter/[0-9]+/", msg.topic) is not None:
                index = get_index(msg.topic)
                if decode_payload(msg.payload) == "":
                    if "counter"+index in var:
                        var.pop("counter"+index)
                else:
                    if "counter"+index not in var:
                        var["counter"+index] = counter.Counter(int(index))
                    if re.search("/counter/[0-9]+/get", msg.topic) is not None:
                        self.set_json_payload_class(var["counter"+index].data.get, msg)
                    elif re.search("/counter/[0-9]+/set", msg.topic) is not None:
                        self.set_json_payload_class(var["counter"+index].data.set, msg)
                    elif re.search("/counter/[0-9]+/config/", msg.topic) is not None:
                        self.set_json_payload_class(var["counter"+index].data.config, msg)
            elif re.search("/counter/", msg.topic) is not None:
                if re.search("/config/", msg.topic) is not None:
                    self.set_json_payload_class(self.counter_all_data.data.config, msg)
                elif re.search("/counter/get", msg.topic) is not None:
                    self.set_json_payload_class(self.counter_all_data.data.get, msg)
                    if self.event_subdata_initialized.is_set() and re.search("/hierarchy$", msg.topic) is not None:
                        hierarchy: Optional[list[dict]] = decode_payload(msg.payload)
                        if hierarchy is not None:
                            if ComponentType.COUNTER.value == hierarchy[0].get("type"):
                                try:
                                    grid_counter_id = self.counter_all_data.get_id_evu_counter()
                                    if grid_counter_id is None:
                                        return
                                    grid_device_id = get_device_id_by_component_id(grid_counter_id)
                                    if grid_device_id is None:
                                        return
                                    grid_configuration = get_component_obj_by_id(grid_counter_id)
                                    if grid_configuration is None:
                                        return
                                    grid_configuration.component_config.color = DEFAULT_COLORS.COUNTER.value
                                    Pub().pub(
                                        f"openWB/system/device/{grid_device_id}/component/{grid_counter_id}/config",
                                        asdict(grid_configuration.component_config)
                                    )
                                except Exception as e:
                                    log.exception(f"Fehler beim Setzen der Farbe für den EVU-Zähler: {e}")
                elif re.search("/counter/set/simulation", msg.topic) is not None:
                    self.counter_all_data.sim_counter.data = dataclass_from_dict(
                        SimCounterState,
                        decode_payload(msg.payload))
                elif re.search("/counter/set", msg.topic) is not None:
                    self.set_json_payload_class(self.counter_all_data.data.set, msg)
        except Exception:
            log.exception("Fehler im subdata-Modul")

    def process_system_topic(self, client: mqtt.Client, var: dict, msg: mqtt.MQTTMessage):
        """ Handler für die System-Topics

        Parameter
        ----------
        var : Dictionary
            enthält aktuelle Daten
        msg :
            enthält Topic und Payload
        """
        try:
            if re.search("/device/[0-9]+/config$", msg.topic) is not None:
                index = get_index(msg.topic)
                if decode_payload(msg.payload) == "":
                    if "device"+index in var:
                        var.pop("device"+index)
                    else:
                        log.error("Es konnte kein Device mit der ID " +
                                  str(index)+" gefunden werden.")
                else:
                    device_config = decode_payload(msg.payload)
                    dev = importlib.import_module(f".devices.{device_config['vendor']}.{device_config['type']}.device",
                                                  "modules")
                    config = dataclass_from_dict(dev.device_descriptor.configuration_factory, device_config)
                    var["device"+index] = (dev.Device if hasattr(dev, "Device") else dev.create_device)(config)
                    # Durch das erneute Subscribe werden die Komponenten mit dem aktualisierten TCP-Client angelegt.
                    client.subscribe(f"openWB/system/device/{index}/component/+/config", 2)
                    client.subscribe(f"openWB/system/device/{index}/error_timestamp", 2)
                    if not self.event_subdata_initialized.is_set():
                        self.processing_counter.add_task()
                        Pub().pub("openWB/system/subdata_initialized", True)
            elif re.search("^.+/device/[0-9]+/component/[0-9]+/simulation$", msg.topic) is not None:
                index = get_index(msg.topic)
                index_second = get_second_index(msg.topic)
                counter = var["device"+index].components["component"+index_second].sim_counter
                state = dataclass_from_dict(SimCounterState, decode_payload(msg.payload))
                current = counter.data
                # A retained snapshot can arrive after local sampling has started. The clock
                # may have moved backwards, so compare both cumulative totals instead of time.
                if msg.retain and current is not None:
                    if state.imported < current.imported or state.exported < current.exported:
                        return
                    if state.imported == current.imported and state.exported == current.exported:
                        return
                counter.data = state
            elif re.search("^.+/device/[0-9]+/error_timestamp$", msg.topic) is not None:
                index = get_index(msg.topic)
                var["device"+index].error_timestamp = decode_payload(msg.payload)
            elif re.search("^.+/device/[0-9]+/component/[0-9]+/config$", msg.topic) is not None:
                index = get_index(msg.topic)
                index_second = get_second_index(msg.topic)
                if decode_payload(msg.payload) == "":
                    if "device"+index in var:
                        if "component"+str(index_second) in var["device"+index].components:
                            var["device"+index].components.pop(
                                "component"+str(index_second))
                            Pub().pub("openWB/system/device/"+str(index) +
                                      "/component/"+str(index_second), "")
                        else:
                            log.error("Es konnte keine Komponente mit der ID " +
                                      str(index_second)+" gefunden werden.")
                    else:
                        log.error("Es konnte kein Device mit der ID " +
                                  str(index)+" gefunden werden.")
                else:
                    # Es darf nicht einfach data["config"] aktualisiert werden, da in der __init__ auch die
                    # TCP-Verbindung aufgebaut wird, deren IP dann nicht aktualisiert werden würde.
                    component_config = decode_payload(msg.payload)
                    component = importlib.import_module(f'.devices.{var["device"+index].device_config.vendor}'
                                                        f'.{var["device"+index].device_config.type}'
                                                        f'.{component_config["type"]}',
                                                        "modules")
                    config = dataclass_from_dict(component.component_descriptor.configuration_factory, component_config)
                    var["device"+index].add_component(config)
                    client.subscribe(f"openWB/system/device/{index}/component/{index_second}/simulation", 2)
                    if not self.event_subdata_initialized.is_set():
                        self.processing_counter.add_task()
                        Pub().pub("openWB/system/subdata_initialized", True)
            elif "mqtt" and "bridge" in msg.topic:
                # do not reconfigure mqtt bridges if topic is received on startup
                if self.event_subdata_initialized.is_set():
                    index = get_index(msg.topic)
                    parent_file = Path(__file__).resolve().parents[2]
                    try:
                        result = run_command(
                            ["php", "-f", str(parent_file / "runs" / "save_mqtt.php"), index, msg.payload])
                        pub_system_message(msg.payload, result, MessageType.SUCCESS)
                    except subprocess.CalledProcessError as e:
                        log.debug(e.stdout)
                        pub_system_message(msg.payload, f'Fehler-Status: {e.returncode}<br />Meldung: {e.stderr}',
                                           MessageType.ERROR)
                else:
                    log.debug("skipping mqtt bridge message on startup")
            elif "mqtt" and "valid_partner_ids" in msg.topic:
                # duplicate topic for remote support service
                log.debug(f"received valid partner ids: {decode_payload(msg.payload)}")
                Pub().pub("openWB-remote/valid_partner_ids", decode_payload(msg.payload))
            # will be moved to separate handler!
            elif "GetRemoteSupport" in msg.topic:
                log.warning("deprecated topic for remote support received!")
                payload = decode_payload(msg.payload)
                splitted = payload.split(";")
                token = splitted[0]
                port = splitted[1] if len(splitted) > 1 else "2223"
                user = splitted[2] if len(splitted) > 2 else "getsupport"
                run_command([str(Path(__file__).resolve().parents[2] / "runs" / "start_remote_support.sh"),
                             token, port, user], process_exception=True)
            elif "openWB/system/backup_password" in msg.topic:
                if self.event_subdata_initialized.is_set():
                    key_file = Path.home() / "backup.key"
                    payload = decode_payload(msg.payload)
                    if payload is None or payload == "":
                        # delete key file
                        if key_file.exists():
                            key_file.unlink()
                    else:
                        # write key file
                        with key_file.open("w") as file:
                            file.write(payload)
            elif "openWB/system/backup_cloud/config" in msg.topic:
                config_dict = decode_payload(msg.payload)
                if config_dict["type"] is None:
                    var["system"].backup_cloud = None
                else:
                    mod = importlib.import_module(".backup_clouds."+config_dict["type"]+".backup_cloud", "modules")
                    config = dataclass_from_dict(mod.device_descriptor.configuration_factory, config_dict)
                    var["system"].backup_cloud = ConfigurableBackupCloud(config, mod.create_backup_cloud)
            elif "openWB/system/backup_cloud/backup_before_update" in msg.topic:
                self.set_json_payload(var["system"].data["backup_cloud"], msg)
            elif ("openWB/system/dataprotection_acknowledged" == msg.topic and
                    decode_payload(msg.payload) is False):
                if self.event_subdata_initialized.is_set():
                    Pub().pub("openWB/set/command/removeCloudBridge/todo",
                              {"command": "removeCloudBridge"})
                else:
                    log.debug("skipping data protection message on startup")
            elif re.search("^.+/io/[0-9]+/config$", msg.topic) is not None:
                index = get_index(msg.topic)
                if decode_payload(msg.payload) == "":
                    if "io"+index in var:
                        var["io"+index].shutdown()
                        if (var[f"io{index}"].config.type == "add_on" and
                                var[f"io{index}"].config.configuration.host == "localhost"):
                            var.pop("iolocal")
                        var.pop("io"+index)
                    else:
                        log.error("Es konnte kein IO-Device mit der ID " +
                                  str(index)+" gefunden werden.")
                else:
                    io_config = decode_payload(msg.payload)
                    if io_config["type"] == "add_on" and io_config["configuration"]["host"] == "localhost":
                        self.event_restart_gpio.set()
                        dev = importlib.import_module(f".internal_chargepoint_handler.{io_config['type']}.api",
                                                      "modules")
                        config = dataclass_from_dict(dev.device_descriptor.configuration_factory, io_config)
                        var["iolocal"] = dev.create_io(config)
                    dev = importlib.import_module(f".io_devices.{io_config['type']}.api",
                                                  "modules")
                    config = dataclass_from_dict(dev.device_descriptor.configuration_factory, io_config)
                    if (self.event_subdata_initialized.is_set() is False or
                            "io"+index not in var or
                            io_config != asdict(var["io"+index].config)):
                        if "io"+index in var:
                            var["io"+index].shutdown()
                        var["io"+index] = dev.create_io(config)
            elif re.search("^.+/io/[0-9]+/set/manual/analog_output", msg.topic) is not None:
                index = get_index(msg.topic)
                self.set_json_payload(var["io"+index].set_manual["analog_output"], msg)
            elif re.search("^.+/io/[0-9]+/set/manual/digital_output", msg.topic) is not None:
                index = get_index(msg.topic)
                self.set_json_payload(var["io"+index].set_manual["digital_output"], msg)
            elif "openWB/system/hostname" == msg.topic:
                if (
                    self.event_subdata_initialized.is_set() and
                    var["system"].data["hostname"] != decode_payload(msg.payload)
                ):
                    pass
                    # log.warning("Änderung der Einstellung 'hostname' erkannt. "
                    #             f"Hostname wird angepasst auf '{decode_payload(msg.payload)}'.")
                    # pub_system_message(
                    #     msg.payload,
                    #     f"Der Hostname wird zu '{decode_payload(msg.payload)}' geändert.<br />"
                    #     "Dieser Vorgang dauert ca. 1 Minute. Bitte nicht ausschalten oder neu starten.",
                    #     MessageType.WARNING
                    # )
                    # try:
                    #     run_command([
                    #         str(Path(__file__).resolve().parents[2] / "runs" / "update_hostname.sh"),
                    #         decode_payload(msg.payload)
                    #     ])
                    # except subprocess.CalledProcessError as e:
                    #     log.error(f"Fehler beim Aktualisieren des Hostnamens: {e}")
                    #     pub_system_message(
                    #         msg.payload,
                    #         f"Fehler beim Aktualisieren des Hostnamens: {e}",
                    #         MessageType.ERROR
                    #     )
                    # pub_system_message(
                    #     msg.payload,
                    #     f"Hostname wurde zu '{decode_payload(msg.payload)}' geändert.<br />"
                    #     "Bitte die openWB <a href=\"/openWB/web/settings/#/System/SystemConfiguration\">"
                    #     "neu starten</a>, damit die Änderungen wirksam werden.",
                    #     MessageType.SUCCESS
                    # )
                self.set_json_payload(var["system"].data, msg)
            elif "openWB/system/pnp_ip" == msg.topic:
                new_pnp_ip = decode_payload(msg.payload)
                if (
                    self.event_subdata_initialized.is_set() and
                    var["system"].data["pnp_ip"] != new_pnp_ip
                ):
                    log.warning("Änderung der Einstellung 'pnp_ip' erkannt. "
                                "Konfiguration wird beim nächsten Neustart angepasst.")
                    pub_system_message(
                        msg.payload,
                        f"Die PnP-IP wird zu <strong>{new_pnp_ip['address']}/{new_pnp_ip['prefix']}</strong> geändert."
                        "<br />Bitte die openWB <a href=\"/openWB/web/settings/#/System/SystemConfiguration\">"
                        "neu starten</a>, damit die Änderungen wirksam werden.",
                        MessageType.WARNING
                    )
                self.set_json_payload(var["system"].data, msg)
            elif "openWB/system/security/user_management_active" == msg.topic:
                user_management_active = decode_payload(msg.payload)
                if (
                    self.event_subdata_initialized.is_set() and
                    var["system"].data["security"]["user_management_active"] != user_management_active
                ):
                    log.warning("Änderung der Einstellung 'user_management_active' erkannt. "
                                "Konfiguration von Mosquitto wird beim nächsten Neustart angepasst.")
                    pub_system_message(
                        msg.payload,
                        f"Benutzerverwaltung wurde {'' if user_management_active else 'de'}aktiviert.<br />"
                        "Bitte die openWB <a href=\"/openWB/web/settings/#/System/SystemConfiguration\">"
                        "neu starten</a>, damit die Änderungen wirksam werden.",
                        MessageType.WARNING
                    )
                self.set_json_payload(var["system"].data["security"], msg)
            else:
                if "module_update_completed" in msg.topic:
                    self.event_module_update_completed.set()
                elif ("openWB/system/available_branches" == msg.topic or
                      "openWB/system/time" == msg.topic):
                    # Logged in update.log, not used in data.data and removed due to readability purposes of main.log.
                    return
                elif "openWB/system/subdata_initialized" == msg.topic:
                    if decode_payload(msg.payload) != "":
                        Pub().pub("openWB/system/subdata_initialized", "")
                        self.processing_counter.task_done()
                elif "openWB/system/update_config_completed" == msg.topic:
                    if decode_payload(msg.payload) != "":
                        Pub().pub("openWB/system/update_config_completed", "")
                        self.event_update_config_completed.set()
                elif "openWB/system/debug_level" == msg.topic:
                    logging.getLogger().setLevel(decode_payload(msg.payload))
                self.set_json_payload(var["system"].data, msg)

        except Exception:
            log.exception("Fehler im subdata-Modul")

    def process_graph_topic(self, var: graph.Graph, msg: mqtt.MQTTMessage):
        """ Handler für die Graph-Topics

        Parameter
        ----------
        var : Dictionary
            enthält aktuelle Daten
        msg :
            enthält Topic und Payload
        """
        try:
            if re.search("/graph/config/", msg.topic) is not None:
                self.set_json_payload_class(var.data.config, msg)
        except Exception:
            log.exception("Fehler im subdata-Modul")

    def process_internal_chargepoint_topic(self, client: mqtt.Client, var: dict, msg: mqtt.MQTTMessage):
        try:
            if re.search("/internal_chargepoint/[0-1]/data/parent_cp", msg.topic) is not None:
                index = get_index(msg.topic)
                if decode_payload(msg.payload) != var[f"cp{index}"].data.parent_cp:
                    log.debug("Neustart des Handlers für den internen Ladepunkt.")
                    self.event_stop_internal_chargepoint.set()
                    self.event_start_internal_chargepoint.set()
                self.set_json_payload_class(var[f"cp{index}"].data, msg)
            elif re.search("/internal_chargepoint/[0-1]/", msg.topic) is not None:
                index = get_index(msg.topic)
                if re.search("/internal_chargepoint/[0-1]/data/", msg.topic) is not None:
                    self.set_json_payload_class(var[f"cp{index}"].data, msg)
                elif re.search("/internal_chargepoint/[0-1]/get/", msg.topic) is not None:
                    self.set_json_payload_class(var[f"cp{index}"].get, msg)
            elif "internal_chargepoint/global_data" in msg.topic:
                self.set_json_payload_class(var["global_data"], msg)
                if decode_payload(msg.payload)["parent_ip"] != var["global_data"].parent_ip:
                    log.debug("Neustart des Handlers für den internen Ladepunkt.")
                    self.event_stop_internal_chargepoint.set()
                    self.event_start_internal_chargepoint.set()
            elif "internal_chargepoint/last_tag" in msg.topic:
                self.set_json_payload_class(var["rfid_data"], msg)
        except Exception:
            log.exception("Fehler im subdata-Modul")

    def set_internal_chargepoint_configured(self):
        for cp in self.cp_data.values():
            if cp.chargepoint.chargepoint_module.config.type == "internal_openwb":
                internal_configured = True
                break
        else:
            internal_configured = False
        self.internal_chargepoint_data["global_data"].configured = internal_configured

    def process_wallbox_socket_topic(self, msg):
        try:
            if msg.topic.startswith("openWB/internal_socket/data/"):
                self.set_json_payload_class(self.wallbox_socket_data.data, msg)
            elif msg.topic.startswith("openWB/internal_socket/get/"):
                self.set_json_payload_class(self.wallbox_socket_data.get, msg)
        except Exception:
            log.exception("Fehler im subdata-Modul für die Wallbox-Steckdose")

    def process_legacy_smarthome_topic(self, client: mqtt.Client, var: counter_all.CounterAll, msg: mqtt.MQTTMessage):
        """ Handler für die SmartHome-Topics des alten

        Parameter
        ----------
        var : Dictionary
            enthält aktuelle Daten
        msg :
            enthält Topic und Payload
        """
        try:
            if "openWB/LegacySmartHome/Status/wattnichtHaus" == msg.topic:
                # keine automatische Zuordnung, da das Topic anders heißt als der Wert in der Datenstruktur
                var.data.set.smarthome_power_excluded_from_home_consumption = decode_payload(msg.payload)
        except Exception:
            log.exception("Fehler im subdata-Modul")

    def process_consumer_topic(self, client: mqtt.Client, var: Dict[str, Consumer], msg: mqtt.MQTTMessage):
        try:
            index = get_index(msg.topic)
            if re.search("openWB/consumer/[0-9]+/", msg.topic) is not None:
                if decode_payload(msg.payload) == "":
                    if "consumer"+index in var:
                        var.pop("consumer"+index)
                else:
                    if f"consumer{index}" not in var:
                        if re.search(
                                r"openWB/consumer/[0-9]+/(module|config|usage|extra_meter)$", msg.topic) is None:
                            return
                        var[f"consumer{index}"] = Consumer(int(index))
                    if re.search("openWB/consumer/[0-9]+/module$", msg.topic) is not None:
                        consumer_config = decode_payload(msg.payload)
                        try:
                            con = importlib.import_module(
                                f".consumers.{consumer_config['vendor']}.{consumer_config['type']}.consumer",
                                "modules")
                            config = dataclass_from_dict(
                                con.device_descriptor.configuration_factory, consumer_config)
                            var["consumer"+index].module = con.create_consumer(config)
                            var["consumer"+index].data.module = config
                            client.subscribe(f"openWB/consumer/{index}/module/simulation", 2)
                            if not self.event_subdata_initialized.is_set():
                                self.processing_counter.add_task()
                                Pub().pub("openWB/system/subdata_initialized", True)
                        except Exception:
                            fault_str = (
                                f"Verbraucher {index}: Modul für "
                                f"{consumer_config.get('vendor')}/{consumer_config.get('type')} konnte nicht "
                                "erstellt werden, siehe Log.")
                            log.exception(fault_str)
                            var["consumer"+index].data.get.fault_state = 2
                            var["consumer"+index].data.get.fault_str = fault_str
                            pub_system_message({}, fault_str, MessageType.ERROR)
                    elif re.search("openWB/consumer/[0-9]+/module/simulation$", msg.topic) is not None:
                        var["consumer"+index].module.sim_counter.data = dataclass_from_dict(
                            SimCounterState, decode_payload(msg.payload))
                    elif re.search("openWB/consumer/[0-9]+/config", msg.topic) is not None:
                        self.set_json_payload_class(var["consumer"+index].data.config, msg)
                    elif re.search("openWB/consumer/[0-9]+/get", msg.topic) is not None:
                        self.set_json_payload_class(var["consumer"+index].data.get, msg)
                    elif re.search("openWB/consumer/[0-9]+/set", msg.topic) is not None:
                        self.set_json_payload_class(var["consumer"+index].data.set, msg)
                    elif re.search("openWB/consumer/[0-9]+/extra_meter", msg.topic) is not None:
                        old_extra_meter = var[f"consumer{index}"].data.extra_meter
                        self.set_json_payload_class(var[f"consumer{index}"].data, msg)
                        if self.event_subdata_initialized.is_set() and old_extra_meter != var[
                                f"consumer{index}"].data.extra_meter:
                            # Only restore the previous meter if its configuration still exists.
                            if f"counter{old_extra_meter}" not in self.counter_data:
                                old_extra_meter = None
                            if self.counter_all_data.update_linked_counter_hierarchy(
                                    int(index),
                                    old_extra_meter,
                                    var[f"consumer{index}"].data.extra_meter):
                                Pub().pub("openWB/set/counter/get/hierarchy",
                                          self.counter_all_data.data.get.hierarchy)
                    elif re.search("openWB/consumer/[0-9]+/usage$", msg.topic) is not None:
                        usage = dataclass_from_dict(Usage, decode_payload(msg.payload))
                        var[f"consumer{index}"].data.usage = usage
                        if (self.event_subdata_initialized.is_set() and
                                self.counter_all_data.update_consumer_loadmanagement_prio(int(index), usage.type)):
                            Pub().pub("openWB/set/counter/get/loadmanagement_prios",
                                      self.counter_all_data.data.get.loadmanagement_prios)
                    elif re.search("openWB/consumer/[0-9]+/control_parameter/", msg.topic) is not None:
                        if re.search("openWB/consumer/[0-9]+/control_parameter/limit", msg.topic) is not None:
                            payload = decode_payload(msg.payload)
                            var[f"consumer{index}"].data.control_parameter.limit = dataclass_from_dict(
                                LoadmanagementLimit, payload)
                        else:
                            self.set_json_payload_class(var[f"consumer{index}"].data.control_parameter, msg)
            elif re.search("/consumer/get/", msg.topic) is not None:
                self.set_json_payload_class(self.consumer_all_data.data.get, msg)
        except Exception:
            log.exception("Fehler im subdata-Modul")
