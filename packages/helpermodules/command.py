import copy
from dataclasses import fields
import importlib
import json
import logging
from random import randrange
import subprocess
from threading import Event
from time import sleep
from typing import Any, Dict, Optional
import re
import traceback
from pathlib import Path

import paho.mqtt.client as mqtt
from paho.mqtt.properties import Properties
from paho.mqtt.reasoncodes import ReasonCode
from control import bat, bridge, counter, pv
from control.chargelog.process_chargelog import get_log_data
from control.chargepoint import chargepoint
from control.chargepoint.chargepoint_template import get_chargepoint_template_default
from control.consumer.consumer_data import Usage
from control.consumer.usage import ConsumerUsage
from control.consumer.consumer_data import Get as ConsumerGet, Set as ConsumerSet
from control.counter_all import counter_all
from control.ev import ev
from control.ev.charge_template import ChargeTemplate, get_new_charge_template
from control.ev.ev_template import EvTemplateData
from control.consumer.consumer_data import ConsumerConfig
from dataclass_utils import asdict
from helpermodules import pub
from helpermodules.abstract_plans import (AutolockPlan, ScheduledChargingPlan,
                                          ScheduledPlanConsumer, TimeChargingPlan, TimeChargingPlanConsumer)
from helpermodules.utils.run_command import run_command
# ToDo: move to module commands if implemented
from modules.backup_clouds.onedrive.api import generateMSALAuthCode, retrieveMSALTokens
from modules.io_devices.eebus.api import create_pub_cert_ski

from helpermodules.broker import BrokerClient
from helpermodules.data_migration.data_migration import MigrateData
from helpermodules.measurement_logging.process_log import (convert_legacy_units, get_daily_log, get_monthly_log,
                                                           get_yearly_log)
from helpermodules.messaging import MessageType, pub_user_message
from helpermodules.mosquitto_dynsec.mosquitto_dynsec import (generate_password_reset_token, get_user_email,
                                                             send_password_reset_to_server, verify_password_reset_token)
from helpermodules.mosquitto_dynsec.role_handler import add_acl_role, remove_acl_role
from helpermodules.mosquitto_dynsec.user_handler import remove_display_user, update_user_password
from helpermodules.create_debug import create_debug_log
from helpermodules.pub import Pub, pub_single
from helpermodules.subdata import SubData
from helpermodules.utils.topic_parser import decode_payload, get_index
from modules.chargepoints.internal_openwb.chargepoint_module import ChargepointModule
from modules.chargepoints.internal_openwb.config import InternalChargepointMode
from modules.common.component_type import ComponentType, special_to_general_type_mapping, type_to_topic_mapping
from modules.common.configurable_vehicle import GeneralVehicleConfig


log = logging.getLogger(__name__)
VERSION_CHECK_BUSY = 75  # Exit status from update_self.sh --check when the version lock is held.
# Same on-disk boot hook as VERSION_RESET_DROP_IN in runs/update_version_helpers.sh.
VERSION_RESET_DROP_IN = Path("/etc/systemd/system/openwb2.service.d/10-version-reset.conf")


class Command:
    """
    """
    # Tuple: (Name der maximalen ID, Regex-Topic zur Ermittlung, Default-Wert)
    MAX_IDS = {
        "nested payload":
        [("autolock_plan", "openWB/chargepoint/template/[0-9]+$", -1),
         ("charge_template_scheduled_plan", "openWB/vehicle/template/charge_template/[0-9]+$", -1),
         ("charge_template_time_charging_plan", "openWB/vehicle/template/charge_template/[0-9]+$", -1),
         ("consumer_scheduled_plan", "openWB/consumer/[0-9]+/usage$", -1),
         ("consumer_time_plan", "openWB/consumer/[0-9]+/usage$", -1)],
        "topic":
        [("mqtt_bridge", "openWB/system/mqtt/bridge", -1),
         ("vehicle", "openWB/vehicle/[0-9]+/name$", 0)],
        "payload":
        [("charge_template", "openWB/vehicle/template/charge_template/[0-9]+$", 0),
         ("chargepoint_template", "openWB/chargepoint/template/[0-9]+$", 0),
         ("device", "openWB/system/device/[0-9]+/config$", -1),
         ("ev_template", "openWB/vehicle/template/ev_template/[0-9]+$", 0),
         ("io_action", "openWB/io/action/[0-9]+/config$", -1),
         ("io_device", "openWB/system/io/[0-9]+/config$", -1)],
    }

    def __init__(self, event_command_completed: Event):
        try:
            self.event_command_completed = event_command_completed
            max_id_received_topics = ProcessBrokerBranch("").get_max_id()
            self._get_max_ids(max_id_received_topics)
            self._get_max_id_hierarchy_by_topics(max_id_received_topics, -1)
        except Exception:
            log.exception("Fehler im Command-Modul")

    def _get_max_ids(self, max_id_received_topics: Dict[str, Any]) -> None:
        """ ermittelt die maximale ID vom Broker """
        plan_extractors = {
            "autolock_plan": lambda p: p.get("autolock", {}).get("plans", []),
            "charge_template_scheduled_plan": lambda p: p.get("chargemode", {}).get("scheduled_charging",
                                                                                    {}).get("plans", []),
            "charge_template_time_charging_plan": lambda p: p.get("time_charging", {}).get("plans", []),
            "consumer_scheduled_plan": lambda p: p.get("scheduled_charging", {}).get("plans", []),
            "consumer_time_plan": lambda p: p.get("time_charging", {}).get("plans", []),
        }
        try:
            for max_id_type in self.MAX_IDS.keys():
                for id_topic, topic_str, default in self.MAX_IDS[max_id_type]:
                    max_id = default
                    for topic, payload in max_id_received_topics.items():
                        try:
                            if max_id_type == "nested payload":
                                if re.search(topic_str, topic) is not None and payload is not None:
                                    extractor = plan_extractors.get(id_topic)
                                    for plan in extractor(payload):
                                        try:
                                            max_id = max(plan["id"], max_id)
                                        except Exception:
                                            log.exception(f"Fehler beim Ermitteln der maximalen ID für {id_topic} "
                                                          f"beim {id_topic}")
                            elif max_id_type == "topic":
                                if re.search(topic_str, topic) is not None:
                                    max_id = max(int(get_index(topic)), max_id)
                            elif max_id_type == "payload":
                                if re.search(topic_str, topic) is not None:
                                    max_id = max(payload["id"], max_id)
                        except Exception:
                            log.exception(f"Fehler beim Ermitteln der maximalen ID für {id_topic}")
                    setattr(self, f'max_id_{id_topic}', max_id)
                    Pub().pub(f"openWB/set/command/max_id/{id_topic}", max_id)
        except Exception:
            log.exception("Fehler im Command-Modul")

    def _get_max_id_hierarchy_by_topics(self, max_id_received_topics: Dict[str, Any], default: int) -> None:
        """Ermittelt die maximale Hierarchie-ID ausschließlich aus Topics."""
        try:
            max_id = default
            hierarchy_topic_pattern = re.compile(r"openWB/(counter|chargepoint|consumer|pv|bat)/[0-9]+(/|$)")
            for topic in max_id_received_topics.keys():
                if hierarchy_topic_pattern.search(topic) is None:
                    continue
                try:
                    max_id = max(max_id, int(get_index(topic)))
                except ValueError:
                    continue

            self.max_id_hierarchy = max_id
            Pub().pub("openWB/set/command/max_id/hierarchy", max_id)
        except Exception:
            log.exception("Fehler im Command-Modul")

    def sub_commands(self):
        """ abonniert alle Topics.
        """
        try:
            # kurze Pause, damit die ID vom Broker ermittelt werden können. Sonst werden noch vorher die retained
            # Topics empfangen, was zu doppelten Meldungen im Protokoll führt.
            sleep(1)
            self.internal_broker_client = BrokerClient("command", self.on_connect, self.on_message)
            self.internal_broker_client.start_infinite_loop()
        except Exception:
            log.exception("Fehler im Command-Modul")

    def on_connect(self,
                   client: mqtt.Client,
                   userdata: Any,
                   flags: mqtt.ConnectFlags,
                   reason_code: ReasonCode,
                   properties: Optional[Properties]) -> None:
        """ connect to broker and subscribe to set topics
        """
        try:
            client.subscribe("openWB/command/#", 2)
        except Exception:
            log.exception("Fehler im Command-Modul")

    def on_message(self, client: mqtt.Client, userdata, msg: mqtt.MQTTMessage):
        """ wartet auf eingehende Topics.
        """
        try:
            if decode_payload(msg.payload) != '':
                if "todo" in msg.topic:
                    payload = decode_payload(msg.payload)
                    with CompleteCommandContext(self.event_command_completed):
                        connection_id = msg.topic.split("/")[2]
                        log.debug(f'Befehl: {payload}, Connection-ID: {connection_id}')
                        # Methoden-Name = Befehl
                        try:
                            func = getattr(self, payload["command"])
                            with ErrorHandlingContext(payload, connection_id):
                                func(connection_id, payload)
                        except Exception:
                            pub_user_message(payload, connection_id, f'Unbekannter Befehl: \'{payload["command"]}\'',
                                             MessageType.ERROR)
                        Pub().pub(msg.topic, "")
        except Exception:
            log.exception("Fehler im Command-Modul")

    def _publish_default_metadata_fields(self, topic_prefix: str, data_obj: object) -> None:
        data_dict = asdict(data_obj)
        for data_field in fields(data_obj):
            topic = data_field.metadata.get("topic")
            if not topic:
                continue
            field_value = data_dict.get(data_field.name)
            Pub().pub(f"{topic_prefix}/{topic}", field_value)

    def addDevice(self, connection_id: str, payload: dict) -> None:
        """ sendet das Topic, zu dem ein neues Device erstellt werden soll.
        """
        new_id = self.max_id_device + 1
        dev = importlib.import_module(f'.devices.{payload["data"]["vendor"]}'
                                      f'.{payload["data"]["type"]}.device',
                                      "modules")
        device_default = asdict(dev.device_descriptor.configuration_factory())
        device_default["id"] = new_id
        Pub().pub(f'openWB/set/system/device/{new_id}/config', device_default)
        self.max_id_device = self.max_id_device + 1
        Pub().pub("openWB/set/command/max_id/device", self.max_id_device)
        pub_user_message(
            payload, connection_id,
            f'Neues Gerät vom Typ \'{payload["data"]["type"]}\' mit ID \'{new_id}\' hinzugefügt.',
            MessageType.SUCCESS)

    def removeDevice(self, connection_id: str, payload: dict) -> None:
        """ löscht ein Device.
        """
        if self.max_id_device >= payload["data"]["id"]:
            device = SubData.system_data.get(f'device{payload["data"]["id"]}')
            if device is not None:
                for component in device.components.values():
                    if self._prevent_linked_meter_removal(connection_id, payload, component.component_config.id):
                        return
            ProcessBrokerBranch(f'system/device/{payload["data"]["id"]}/').remove_topics()
            pub_user_message(payload, connection_id, f'Gerät mit ID \'{payload["data"]["id"]}\' gelöscht.',
                             MessageType.SUCCESS)
        else:
            log.error(
                payload, connection_id,
                f'Die ID \'{payload["data"]["id"]}\' ist größer als die maximal vergebene ID \'{self.max_id_device}\'.',
                MessageType.ERROR)

    def addIoAction(self, connection_id: str, payload: dict) -> None:
        new_id = self.max_id_io_action + 1
        dev = importlib.import_module(f".io_actions.{'.'.join(payload['data']['type'])}.api",
                                      "modules")
        descriptor = dev.device_descriptor.configuration_factory()
        device_default = asdict(descriptor)
        device_default["id"] = new_id
        Pub().pub(f'openWB/set/io/action/{new_id}/config', device_default)
        self.max_id_io_action = new_id
        Pub().pub("openWB/set/command/max_id/io_action", self.max_id_io_action)
        # add ACL roles for IO action access, if user management is active
        if SubData.system_data["system"].data["security"]["user_management_active"]:
            add_acl_role("io-action-<id>-access", new_id)
        pub_user_message(
            payload, connection_id,
            f'Neue IO-Aktion vom Typ \'{" / ".join(payload["data"]["type"])}\' mit ID \'{new_id}\' hinzugefügt.',
            MessageType.SUCCESS)

    def removeIoAction(self, connection_id: str, payload: dict) -> None:
        if self.max_id_io_action >= payload["data"]["id"]:
            ProcessBrokerBranch(f'io/action/{payload["data"]["id"]}/').remove_topics()
            # remove ACL roles for IO action access, if user management is active
            if SubData.system_data["system"].data["security"]["user_management_active"]:
                remove_acl_role("io-action-<id>-access", payload["data"]["id"])
            pub_user_message(payload, connection_id, f'IO-Aktion mit ID \'{payload["data"]["id"]}\' gelöscht.',
                             MessageType.SUCCESS)
        else:
            log.error(
                payload, connection_id,
                f'Die ID \'{payload["data"]["id"]}\' ist größer als die maximal vergebene '
                f'ID \'{self.max_id_io_action}\'.',
                MessageType.ERROR)

    def addIoDevice(self, connection_id: str, payload: dict) -> None:
        """ sendet das Topic, zu dem ein neues Io-Device erstellt werden soll.
        """
        new_id = self.max_id_io_device + 1
        dev = importlib.import_module(".io_devices."+payload["data"]["type"]+".api", "modules")
        descriptor = dev.device_descriptor.configuration_factory()
        device_default = asdict(descriptor)
        device_default["id"] = new_id
        Pub().pub(f'openWB/set/system/io/{new_id}/config', device_default)
        self.max_id_io_device = new_id
        Pub().pub("openWB/set/command/max_id/io_device", self.max_id_io_device)
        # add ACL roles for IO device access, if user management is active
        if SubData.system_data["system"].data["security"]["user_management_active"]:
            add_acl_role("io-device-<id>-access", new_id)
            if device_default["output"]["digital"] or device_default["output"]["analog"]:
                add_acl_role("io-device-<id>-write-access", new_id)
        pub_user_message(
            payload, connection_id,
            f'Neues IO-Gerät vom Typ \'{payload["data"]["type"]}\' mit ID \'{new_id}\' hinzugefügt.',
            MessageType.SUCCESS)

    def removeIoDevice(self, connection_id: str, payload: dict) -> None:
        """ löscht ein Io-Device.
        """
        if self.max_id_io_device >= payload["data"]["id"]:
            ProcessBrokerBranch(f'system/io/{payload["data"]["id"]}/').remove_topics()
            ProcessBrokerBranch(f'io/states/{payload["data"]["id"]}/').remove_topics()
            # remove ACL roles for IO device access, if user management is active
            if SubData.system_data["system"].data["security"]["user_management_active"]:
                remove_acl_role("io-device-<id>-access", payload["data"]["id"])
                remove_acl_role("io-device-<id>-write-access", payload["data"]["id"])
            pub_user_message(payload, connection_id, f'IO-Gerät mit ID \'{payload["data"]["id"]}\' gelöscht.',
                             MessageType.SUCCESS)
        else:
            log.error(
                payload, connection_id,
                f'Die ID \'{payload["data"]["id"]}\' ist größer als die maximal vergebene '
                f'ID \'{self.max_id_io_device}\'.',
                MessageType.ERROR)

    def addChargepoint(self, connection_id: str, payload: dict) -> None:
        """ sendet das Topic, zu dem ein neuer Chargepoint erstellt werden soll.
        """
        def setup_added_chargepoint():
            Pub().pub(f'openWB/chargepoint/{new_id}/config', chargepoint_config)
            {Pub().pub(f"openWB/chargepoint/{new_id}/get/"+k, v) for (k, v) in asdict(chargepoint.Get()).items()}
            charge_template = SubData.ev_charge_template_data[f"ct{SubData.ev_data['ev0'].data.charge_template}"]
            charge_template = asdict(charge_template.data)
            Pub().pub(f'openWB/chargepoint/{new_id}/set/charge_template', charge_template)
            Pub().pub(f'openWB/chargepoint/{new_id}/set/manual_lock', False)
            self.max_id_hierarchy = self.max_id_hierarchy + 1
            Pub().pub("openWB/set/command/max_id/hierarchy", self.max_id_hierarchy)
            if self.max_id_chargepoint_template == -1:
                self.addChargepointTemplate("addChargepoint", {})
            if self.max_id_vehicle == -1:
                self.addVehicle("addChargepoint", {})
            # add ACL roles for charge point access, if user management is active
            if SubData.system_data["system"].data["security"]["user_management_active"]:
                add_acl_role("chargepoint-<id>-access", new_id)
                if chargepoint_config["type"] == "mqtt":
                    add_acl_role("chargepoint-<id>-write-access", new_id)
            pub_user_message(payload, connection_id, f'Neuer Ladepunkt mit ID \'{new_id}\' wurde erstellt.',
                             MessageType.SUCCESS)
        new_id = self.max_id_hierarchy + 1
        log.info(f'Neuer Ladepunkt mit ID \'{new_id}\' wird hinzugefügt.')
        chargepoint_config = chargepoint.get_chargepoint_config_default()
        # chargepoint_default["id"] = new_id
        module = importlib.import_module(".chargepoints." + payload["data"]["type"] + ".chargepoint_module", "modules")
        chargepoint_config.update(asdict(
            module.chargepoint_descriptor.configuration_factory()).items())
        check_num_msg = self._check_max_num_of_internal_chargepoints(chargepoint_config)
        if check_num_msg is not None:
            pub_user_message(
                payload, connection_id, f"{check_num_msg} Wenn Du weitere Ladepunkte anbinden willst, musst Du "
                "diese als secondary openWB anbinden. Die weiteren Ladepunkte in den Steuerungsmodus 'secondary'"
                " versetzen.", MessageType.ERROR)
            return
        chargepoint_config["id"] = new_id
        chargepoint_config["name"] = f'{chargepoint_config["name"]} {new_id}'
        try:
            evu_counter = SubData.counter_all_data.get_id_evu_counter()
            SubData.counter_all_data.hierarchy_add_item_below(new_id, ComponentType.CHARGEPOINT, evu_counter)
            setup_added_chargepoint()
            # Publish hierarchy to ensure the new component is recognized in the system before hierarchy check is failed
            Pub().pub("openWB/set/counter/get/hierarchy", SubData.counter_all_data.data.get.hierarchy)
        except (TypeError, IndexError):
            if chargepoint_config["type"] == 'internal_openwb' and SubData.general_data.data.extern:
                # es gibt noch keinen EVU-Zähler
                hierarchy = ([{
                              "id": new_id,
                              "type": ComponentType.CHARGEPOINT.value,
                              "children": []
                              }] +
                             SubData.counter_all_data.data.get.hierarchy)
                Pub().pub("openWB/set/counter/get/hierarchy", hierarchy)
                SubData.counter_all_data.data.get.hierarchy = hierarchy
                setup_added_chargepoint()
            else:
                pub_user_message(payload, connection_id,
                                 "Bitte zuerst einen EVU-Zähler konfigurieren oder in den Steuerungsmodus 'secondary' "
                                 "umschalten.",
                                 MessageType.ERROR)

    MAX_NUM_OF_DUOS_REACHED = ("Es können maximal zwei interne Ladepunkte für eine openWB Series 1/2 Duo konfiguriert "
                               "werden.")
    MAX_NUM_REACHED = ("Es kann maximal ein interner Ladepunkt für eine openWB Series 1/2 Buchse, Custom, "
                       "Standard oder Standard+ konfiguriert werden. Wenn ein zweiter Ladepunkt für eine "
                       "Duo hinzugefügt werden soll, muss auch für den ersten Ladepunkt Bauart 'Duo' "
                       "gewählt und gespeichert werden.")

    def _check_max_num_of_internal_chargepoints(self, config: Dict) -> Optional[str]:
        if config["type"] == 'internal_openwb':
            count_series_socket = 0
            count_duo = 0
            for cp in SubData.cp_data.values():
                if isinstance(cp.chargepoint.chargepoint_module, ChargepointModule):
                    if (cp.chargepoint.chargepoint_module.config.configuration.mode ==
                            InternalChargepointMode.DUO.value or
                            cp.chargepoint.chargepoint_module.config.configuration.mode ==
                            InternalChargepointMode.SE.value):
                        count_duo += 1
                    else:
                        count_series_socket += 1
            if count_series_socket == 0 and count_duo == 0:
                return None
            elif count_duo == 1:
                # Wenn es genau eine Duo gibt, darf noch ein LP hinzugefügt werden.
                return None
            elif count_duo >= 1:
                return self.MAX_NUM_OF_DUOS_REACHED
            else:
                return self.MAX_NUM_REACHED
        else:
            return None

    def removeChargepoint(self, connection_id: str, payload: dict) -> None:
        """ löscht ein Ladepunkt.
        """
        cp_id = payload["data"]["id"]
        if self.max_id_hierarchy < cp_id:
            pub_user_message(
                payload, connection_id,
                f'Die ID \'{cp_id}\' ist größer als die maximal vergebene '
                f'ID \'{self.max_id_hierarchy}\'.', MessageType.ERROR)
            return
        cp = SubData.cp_data.get(f"cp{cp_id}", None)
        if cp is None:
            pub_user_message(
                payload, connection_id,
                f'Ladepunkt mit ID \'{cp_id}\' existiert nicht.', MessageType.ERROR)
            return
        for consumer in SubData.consumer_data.values():
            module = consumer.data.module
            if (getattr(module, "type", None) == "wallbox_socket" and
                    module.configuration.chargepoint_id == cp_id):
                pub_user_message(
                    payload, connection_id,
                    f'Ladepunkt mit ID \'{cp_id}\' kann nicht gelöscht werden, da er der Wallbox-Steckdose '
                    f'\'{module.name}\' zugeordnet ist. Bitte zuerst die Zuordnung bei der Wallbox-Steckdose ändern.',
                    MessageType.ERROR)
                return
        cp_type = cp.chargepoint.data.config.type
        if cp_type == "external_openwb":
            cp_ip = cp.chargepoint.data.config.configuration.get("ip_address")
            if cp_ip is not None:
                # check if ip is used in other charge points, if not remove display user
                for cp in SubData.cp_data.values():
                    if (
                        cp.chargepoint.data.config.configuration.get("ip_address", None) == cp_ip
                        and cp.chargepoint.num != cp_id
                    ):
                        log.info(f"IP {cp_ip} is still used by cp{cp.chargepoint.num}, not removing display user")
                        break
                else:
                    remove_display_user(cp_ip)
        # remove ACL roles for charge point access, if user management is active
        if SubData.system_data["system"].data["security"]["user_management_active"]:
            remove_acl_role("chargepoint-<id>-access", cp_id)
            remove_acl_role("chargepoint-<id>-write-access", cp_id)
        ProcessBrokerBranch(f'chargepoint/{cp_id}/').remove_topics()
        SubData.counter_all_data.hierarchy_remove_item(cp_id)
        Pub().pub("openWB/set/counter/get/hierarchy", SubData.counter_all_data.data.get.hierarchy)
        pub_user_message(payload, connection_id,
                         f'Ladepunkt mit ID \'{cp_id}\' gelöscht.', MessageType.SUCCESS)

    def addChargepointTemplate(self, connection_id: str, payload: dict) -> None:
        """ sendet das Topic, zu dem ein neues Ladepunkt-Profil erstellt werden soll.
        """
        new_id = self.max_id_chargepoint_template + 1
        # check if "payload" contains "data.copy"
        if "data" in payload and "copy" in payload["data"]:
            new_chargepoint_template = asdict(SubData.cp_template_data[f'cpt{payload["data"]["copy"]}'].data).copy()
            new_chargepoint_template["name"] = f'Kopie von {new_chargepoint_template["name"]}'
        else:
            new_chargepoint_template = get_chargepoint_template_default()
            new_chargepoint_template["name"] = f'{new_chargepoint_template["name"]} {new_id}'
        new_chargepoint_template["id"] = new_id
        # if copying a template, increase id of autolock plans
        if "data" in payload and "copy" in payload["data"]:
            for plan in new_chargepoint_template["autolock"]["plans"]:
                plan["id"] = self.max_id_autolock_plan + 1
                self.max_id_autolock_plan += 1
            Pub().pub("openWB/set/command/max_id/autolock_plan", self.max_id_autolock_plan)
        Pub().pub(f'openWB/set/chargepoint/template/{new_id}', new_chargepoint_template)
        self.max_id_chargepoint_template = self.max_id_chargepoint_template + 1
        Pub().pub("openWB/set/command/max_id/chargepoint_template",
                  self.max_id_chargepoint_template)
        pub_user_message(
            payload, connection_id,
            f'Neues Ladepunkt-Profil mit ID \'{new_id}\' hinzugefügt.',
            MessageType.SUCCESS)

    def removeChargepointTemplate(self, connection_id: str, payload: dict) -> None:
        """ löscht ein Ladepunkt-Profil.
        """
        if self.max_id_chargepoint_template < payload["data"]["id"]:
            pub_user_message(
                payload, connection_id,
                f'Die ID \'{payload["data"]["id"]}\' ist größer als '
                f'die maximal vergebene ID \'{self.max_id_chargepoint_template}\'.', MessageType.ERROR)
        if payload["data"]["id"] > 0:
            ProcessBrokerBranch(f'chargepoint/template/{payload["data"]["id"]}/').remove_topics()
            pub_user_message(payload, connection_id,
                             f'Ladepunkt-Profil mit ID \'{payload["data"]["id"]}\' gelöscht.',
                             MessageType.SUCCESS)
        else:
            pub_user_message(payload, connection_id, "Ladepunkt-Profil mit ID 0 darf nicht gelöscht werden.",
                             MessageType.ERROR)

    def addAutolockPlan(self, connection_id: str, payload: dict) -> None:
        """ sendet das Topic, zu dem ein neuer Zielladen-Plan erstellt werden soll.
        """
        # check if "payload" contains "data.copy"
        if "data" in payload and "copy" in payload["data"]:
            for plan in SubData.cp_template_data[f'cpt{payload["data"]["template"]}'].data.autolock.plans:
                if plan.id == payload["data"]["copy"]:
                    new_autolock_plan = copy.deepcopy(plan)
                    break
            new_autolock_plan.name = f'Kopie von {new_autolock_plan.name}'
        else:
            new_autolock_plan = AutolockPlan()
        new_id = self.max_id_autolock_plan + 1
        new_autolock_plan.id = new_id
        SubData.cp_template_data[f'cpt{payload["data"]["template"]}'].data.autolock.plans.append(
            new_autolock_plan)
        Pub().pub(f'openWB/set/chargepoint/template/{payload["data"]["template"]}',
                  asdict(SubData.cp_template_data[f'cpt{payload["data"]["template"]}'].data))
        self.max_id_autolock_plan = new_id
        Pub().pub("openWB/set/command/max_id/autolock_plan", new_id)
        pub_user_message(
            payload, connection_id,
            f'Neuer Plan für Sperren nach Uhrzeit mit ID \'{new_id}\' zu Profil '
            f'\'{payload["data"]["template"]}\' hinzugefügt.',
            MessageType.SUCCESS)

    def removeAutolockPlan(self, connection_id: str, payload: dict) -> None:
        """ löscht einen Zielladen-Plan.
        """
        if self.max_id_autolock_plan < payload["data"]["plan"]:
            pub_user_message(
                payload, connection_id,
                f'Die ID \'{payload["data"]["plan"]}\' ist größer als die '
                f'maximal vergebene ID \'{self.max_id_autolock_plan}\'.', MessageType.ERROR)
        for plan in SubData.cp_template_data[f'cpt{payload["data"]["template"]}'].data.autolock.plans:
            if plan.id == payload["data"]["plan"]:
                SubData.cp_template_data[f'cpt{payload["data"]["template"]}'].data.autolock.plans.remove(plan)
                break
        Pub().pub(
            f'openWB/set/chargepoint/template/{payload["data"]["template"]}',
            asdict(SubData.cp_template_data[f'cpt{payload["data"]["template"]}'].data))
        pub_user_message(
            payload, connection_id,
            f'Plan für Sperren nach Uhrzeit mit ID \'{payload["data"]["plan"]}\' vom Profil '
            f'\'{payload["data"]["template"]}\' gelöscht.',
            MessageType.SUCCESS)

    def addChargeTemplate(self, connection_id: str, payload: dict) -> None:
        """ sendet das Topic, zu dem ein neues Lade-Profil erstellt werden soll.
        """
        new_id = self.max_id_charge_template + 1
        self.max_id_charge_template = new_id
        # check if "payload" contains "data.copy"
        if "data" in payload and "copy" in payload["data"]:
            new_charge_template = copy.deepcopy(SubData.ev_charge_template_data[f'ct{payload["data"]["copy"]}'].data)
            new_charge_template.name = f'Kopie von {new_charge_template.name}'
            for plan in new_charge_template.chargemode.scheduled_charging.plans:
                plan.id = self.max_id_charge_template_scheduled_plan + 1
                self.max_id_charge_template_scheduled_plan += 1
            Pub().pub("openWB/set/command/max_id/charge_template_scheduled_plan",
                      self.max_id_charge_template_scheduled_plan)
            for plan in new_charge_template.time_charging.plans:
                plan.id = self.max_id_charge_template_time_charging_plan + 1
                self.max_id_charge_template_time_charging_plan += 1
            Pub().pub("openWB/set/command/max_id/charge_template_time_charging_plan",
                      self.max_id_charge_template_time_charging_plan)
            new_charge_template = asdict(new_charge_template)
        else:
            new_charge_template = get_new_charge_template()
            new_charge_template["name"] = f'{new_charge_template["name"]} {new_id}'
        new_charge_template["id"] = new_id

        Pub().pub("openWB/set/command/max_id/charge_template", new_id)
        Pub().pub(f"openWB/set/vehicle/template/charge_template/{new_id}", new_charge_template)
        pub_user_message(payload, connection_id,
                         f'Neues Lade-Profil mit ID \'{new_id}\' hinzugefügt.',
                         MessageType.SUCCESS)

    def removeChargeTemplate(self, connection_id: str, payload: dict) -> None:
        """ löscht ein Lade-Profil.
        """
        if self.max_id_charge_template < payload["data"]["id"]:
            log.error(payload, connection_id, "Die ID ist größer als die maximal vergebene ID.",
                      MessageType.ERROR)
        if payload["data"]["id"] > 0:
            ProcessBrokerBranch(f'vehicle/template/charge_template/{payload["data"]["id"]}/').remove_topics()
            pub_user_message(
                payload, connection_id,
                f'Lade-Profil mit ID \'{payload["data"]["id"]}\' gelöscht.',
                MessageType.SUCCESS)
        else:
            pub_user_message(payload, connection_id, "Lade-Profil mit ID 0 darf nicht gelöscht werden.",
                             MessageType.ERROR)

    def _get_charge_template_by_source(self, payload: dict) -> ChargeTemplate:
        """ gibt das ChargeTemplate-Objekt zurück, je nachdem ob es sich um das persistente Ladeprofil oder das
        Ladeprofil des Ladepunkts handelt.
        """
        if payload["data"]["changed_in_theme"]:
            charge_template = SubData.cp_data[
                f"cp{payload['data']['chargepoint']}"].chargepoint.data.set.charge_template
        else:
            charge_template = SubData.ev_charge_template_data[f'ct{payload["data"]["template"]}']
        return charge_template

    def _pub_charge_template_to_source(self, payload: dict, charge_template: ChargeTemplate) -> None:
        """ veröffentlicht das ChargeTemplate-Objekt, je nachdem ob es sich um das persistente Ladeprofil oder das
        Ladeprofil des Ladepunkts handelt.
        """
        if payload["data"]["changed_in_theme"]:
            Pub().pub(
                f'openWB/set/chargepoint/{payload["data"]["chargepoint"]}/set/charge_template',
                asdict(charge_template.data))
        else:
            Pub().pub(
                f'openWB/set/vehicle/template/charge_template/{payload["data"]["template"]}',
                asdict(charge_template.data))

    def addChargeTemplateSchedulePlan(self, connection_id: str, payload: dict) -> None:
        """ sendet das Topic, zu dem ein neuer Zielladen-Plan erstellt werden soll.
        """
        charge_template = self._get_charge_template_by_source(payload)
        # check if "payload" contains "data.copy"
        if "data" in payload and "copy" in payload["data"]:
            for plan in charge_template.data.chargemode.scheduled_charging.plans:
                if plan.id == payload["data"]["copy"]:
                    new_charge_template_schedule_plan = copy.deepcopy(plan)
                    break
            new_charge_template_schedule_plan.name = f'Kopie von {new_charge_template_schedule_plan.name}'
        else:
            new_charge_template_schedule_plan = ScheduledChargingPlan()
        new_id = self.max_id_charge_template_scheduled_plan + 1
        new_charge_template_schedule_plan.id = new_id
        charge_template.data.chargemode.scheduled_charging.plans.append(new_charge_template_schedule_plan)
        self._pub_charge_template_to_source(payload, charge_template)
        self.max_id_charge_template_scheduled_plan = new_id
        Pub().pub(
            "openWB/set/command/max_id/charge_template_scheduled_plan", new_id)
        pub_user_message(
            payload, connection_id,
            f'Neuer Zielladen-Plan mit ID \'{new_id}\' zu Profil '
            f'\'{payload["data"]["template"]}\' hinzugefügt.',
            MessageType.SUCCESS)

    def removeChargeTemplateSchedulePlan(self, connection_id: str, payload: dict) -> None:
        """ löscht einen Zielladen-Plan.
        """
        charge_template = self._get_charge_template_by_source(payload)
        if self.max_id_charge_template_scheduled_plan < payload["data"]["plan"]:
            log.error(
                payload, connection_id,
                f'Die ID \'{payload["data"]["plan"]}\' ist größer als die maximal vergebene '
                f'ID \'{self.max_id_charge_template_scheduled_plan}\'.', MessageType.ERROR)
        for plan in charge_template.data.chargemode.scheduled_charging.plans:
            if plan.id == payload["data"]["plan"]:
                charge_template.data.chargemode.scheduled_charging.plans.remove(plan)
                break
        self._pub_charge_template_to_source(payload, charge_template)
        pub_user_message(
            payload, connection_id,
            f'Zielladen-Plan mit ID \'{payload["data"]["plan"]}\' von Profil '
            f'{payload["data"]["template"]}\' gelöscht.',
            MessageType.SUCCESS)

    def addChargeTemplateTimeChargingPlan(self, connection_id: str, payload: dict) -> None:
        """ sendet das Topic, zu dem ein neuer Zeitladen-Plan erstellt werden soll.
        """
        charge_template = self._get_charge_template_by_source(payload)
        # check if "payload" contains "data.copy"
        if "data" in payload and "copy" in payload["data"]:
            for plan in charge_template.data.time_charging.plans:
                if plan.id == payload["data"]["copy"]:
                    new_time_charging_plan = copy.deepcopy(plan)
                    break
            new_time_charging_plan.name = f'Kopie von {new_time_charging_plan.name}'
        else:
            new_time_charging_plan = TimeChargingPlan()
        new_id = self.max_id_charge_template_time_charging_plan + 1
        new_time_charging_plan.id = new_id
        charge_template.data.time_charging.plans.append(new_time_charging_plan)
        self._pub_charge_template_to_source(payload, charge_template)
        self.max_id_charge_template_time_charging_plan = new_id
        Pub().pub(
            "openWB/set/command/max_id/charge_template_time_charging_plan", new_id)
        pub_user_message(
            payload, connection_id,
            f'Neuer Zeitladen-Plan mit ID \'{new_id}\' zu Profil '
            f'{payload["data"]["template"]}\' hinzugefügt.', MessageType.SUCCESS)

    def removeChargeTemplateTimeChargingPlan(self, connection_id: str, payload: dict) -> None:
        """ löscht einen Zeitladen-Plan.
        """
        charge_template = self._get_charge_template_by_source(payload)
        if self.max_id_charge_template_time_charging_plan < payload["data"]["plan"]:
            log.error(payload, connection_id, "Die ID ist größer als die maximal vergebene ID.",
                      MessageType.ERROR)
        for plan in charge_template.data.time_charging.plans:
            if plan.id == payload["data"]["plan"]:
                charge_template.data.time_charging.plans.remove(plan)
                break
        self._pub_charge_template_to_source(payload, charge_template)
        pub_user_message(
            payload, connection_id,
            f'Zeitladen-Plan mit ID \'{payload["data"]["plan"]}\' zu Profil '
            f'\'{payload["data"]["template"]}\' gelöscht.', MessageType.SUCCESS)

    def addComponent(self, connection_id: str, payload: dict) -> None:
        """ sendet das Topic, zu dem eine neue Komponente erstellt werden soll.
        """
        def set_default(topic: str, defaults: dict):
            for k, v in defaults.items():
                Pub().pub(f'{topic}/{k}', v)
        new_id = self.max_id_hierarchy + 1
        component = importlib.import_module(f'.devices.{payload["data"]["deviceVendor"]}'
                                            f'.{payload["data"]["deviceType"]}.{payload["data"]["type"]}',
                                            "modules")
        component_default = asdict(component.component_descriptor.configuration_factory())
        component_default["id"] = new_id
        general_type = special_to_general_type_mapping(payload["data"]["type"])
        try:
            SubData.counter_all_data.hierarchy_add_item_below_evu(new_id, general_type)
        except ValueError:
            pub_user_message(payload, connection_id, counter_all.CounterAll.MISSING_EVU_COUNTER, MessageType.ERROR)
            return
        # Bei Zählern müssen noch Standardwerte veröffentlicht werden.
        if general_type == ComponentType.BAT:
            topic = f"openWB/set/bat/{new_id}"
            set_default(f"{topic}/get", asdict(bat.Get()))
        elif general_type == ComponentType.COUNTER:
            topic = f"openWB/set/counter/{new_id}"
            set_default(f"{topic}/config", counter.get_counter_default_config())
            set_default(f"{topic}/get", asdict(counter.Get()))
        elif general_type == ComponentType.INVERTER:
            topic = f"openWB/set/pv/{new_id}"
            set_default(f"{topic}/config", pv.get_inverter_default_config())
            set_default(f"{topic}/get", asdict(pv.Get()))
        Pub().pub(f'openWB/set/system/device/{payload["data"]["deviceId"]}/component/{new_id}/config',
                  component_default)
        # Publish hierarchy to ensure the new component is recognized in the system before hierarchy check is failed
        Pub().pub("openWB/set/counter/get/hierarchy", SubData.counter_all_data.data.get.hierarchy)
        self.max_id_hierarchy = self.max_id_hierarchy + 1
        Pub().pub("openWB/set/command/max_id/hierarchy",
                  self.max_id_hierarchy)
        # add ACL roles for component access, if user management is active
        if SubData.system_data["system"].data["security"]["user_management_active"]:
            add_acl_role(f"{general_type.value}-<id>-access", new_id)
        pub_user_message(
            payload, connection_id,
            f'Neue Komponente vom Typ \'{payload["data"]["type"]}\' mit ID \'{new_id}\' hinzugefügt.',
            MessageType.SUCCESS)

    def _prevent_linked_meter_removal(self, connection_id: str, payload: dict, component_id: int) -> bool:
        for consumer in SubData.consumer_data.values():
            if consumer.data.extra_meter is not None and consumer.data.extra_meter == component_id:
                pub_user_message(
                    payload, connection_id,
                    f'Zähler mit ID \'{component_id}\' kann nicht gelöscht werden, da er beim Verbraucher '
                    f'\'{consumer.data.module.name if consumer.data.module is not None else "Verbraucher"}\' als '
                    'separate Leistungsmessung zugeordnet ist. Bitte zuerst die Zuordnung beim Verbraucher ändern.',
                    MessageType.ERROR)
                return True
        return False

    def removeComponent(self, connection_id: str, payload: dict) -> None:
        """ löscht eine Komponente.
        """
        if self.max_id_hierarchy < payload["data"]["id"]:
            log.error(payload, connection_id,
                      "Die ID ist größer als die maximal vergebene ID.", MessageType.ERROR)
        if self._prevent_linked_meter_removal(connection_id, payload, payload["data"]["id"]):
            return
        branch = f'system/device/{payload["data"]["deviceId"]}/component/{payload["data"]["id"]}/'
        ProcessBrokerBranch(branch).remove_topics()
        # remove ACL roles for component access, if user management is active
        if SubData.system_data["system"].data["security"]["user_management_active"]:
            remove_acl_role(f"{special_to_general_type_mapping(payload['data']['type']).value}-<id>-access",
                            payload["data"]["id"])
            remove_acl_role(f"{special_to_general_type_mapping(payload['data']['type']).value}-<id>-write-access",
                            payload["data"]["id"])
        pub_user_message(
            payload, connection_id,
            f'Komponente mit ID \'{payload["data"]["id"]}\' gelöscht.', MessageType.SUCCESS)

    def addEvTemplate(self, connection_id: str, payload: dict) -> None:
        """ sendet das Topic, zu dem ein neues Fahrzeug-Profil erstellt werden soll.
        """
        new_id = self.max_id_ev_template + 1
        # check if "payload" contains "data.copy"
        if "data" in payload and "copy" in payload["data"]:
            new_ev_template = asdict(SubData.ev_template_data[f"et{payload['data']['copy']}"].data).copy()
            new_ev_template["name"] = f'Kopie von {new_ev_template["name"]}'
        else:
            new_ev_template = asdict(EvTemplateData())
            new_ev_template["name"] = f'{new_ev_template["name"]} {new_id}'
        new_ev_template["id"] = new_id
        self.max_id_ev_template = new_id
        Pub().pub(f'openWB/set/vehicle/template/ev_template/{new_id}', new_ev_template)
        Pub().pub("openWB/set/command/max_id/ev_template", new_id)
        pub_user_message(
            payload, connection_id,
            f'Neues Fahrzeug-Profil mit ID \'{new_id}\' hinzugefügt.', MessageType.SUCCESS)

    def removeEvTemplate(self, connection_id: str, payload: dict) -> None:
        """ löscht ein Fahrzeug-Profil.
        """
        if self.max_id_ev_template < payload["data"]["id"]:
            log.error(payload, connection_id,
                      "Die ID ist größer als die maximal vergebene ID.", MessageType.ERROR)
        if payload["data"]["id"] > 0:
            ProcessBrokerBranch(f'vehicle/template/ev_template/{payload["data"]["id"]}/').remove_topics()
            pub_user_message(
                payload, connection_id,
                f'Fahrzeug-Profil mit ID \'{payload["data"]["id"]}\' gelöscht.', MessageType.SUCCESS)
        else:
            pub_user_message(payload, connection_id,
                             "Fahrzeug-Profil mit ID 0 darf nicht gelöscht werden.", MessageType.ERROR)

    def addVehicle(self, connection_id: str, payload: dict) -> None:
        """ sendet das Topic, zu dem ein neues Vehicle erstellt werden soll.
        """
        new_id = self.max_id_vehicle + 1
        vehicle_default = ev.get_vehicle_default()
        vehicle_default["name"] = f'{vehicle_default["name"]} {new_id}'
        for default in vehicle_default:
            Pub().pub(f"openWB/set/vehicle/{new_id}/{default}", vehicle_default[default])
        Pub().pub(f"openWB/set/vehicle/{new_id}/soc_module/config", {"type": None, "configuration": {}})
        Pub().pub(f"openWB/set/vehicle/{new_id}/soc_module/general_config", asdict(GeneralVehicleConfig()))
        self.max_id_vehicle = self.max_id_vehicle + 1
        Pub().pub("openWB/set/command/max_id/vehicle", self.max_id_vehicle)
        # Default-Mäßig werden die Profile 0 zugewiesen, wenn diese noch nicht existieren -> anlegen
        if self.max_id_charge_template == -1:
            self.addChargeTemplate("addVehicle", {})
        if self.max_id_ev_template == -1:
            self.addEvTemplate("addVehicle", {})
        # add ACL roles for vehicle access, if user management is active
        if SubData.system_data["system"].data["security"]["user_management_active"]:
            add_acl_role("vehicle-<id>-access", new_id)
        SubData.counter_all_data.add_loadmanagement_prio_item(ComponentType.VEHICLE, new_id)
        Pub().pub("openWB/set/counter/get/loadmanagement_prios",
                  SubData.counter_all_data.data.get.loadmanagement_prios)
        pub_user_message(payload, connection_id, f'Neues EV mit ID \'{new_id}\' hinzugefügt.', MessageType.SUCCESS)

    def removeVehicle(self, connection_id: str, payload: dict) -> None:
        """ löscht ein Vehicle.
        """
        if self.max_id_vehicle < payload["data"]["id"]:
            log.error(payload, connection_id,
                      "Die ID ist größer als die maximal vergebene ID.", MessageType.ERROR)
        if payload["data"]["id"] > 0:
            Pub().pub(f'openWB/vehicle/{payload["data"]["id"]}', "")
            ProcessBrokerBranch(f'vehicle/{payload["data"]["id"]}/').remove_topics()
            # remove ACL roles for vehicle access, if user management is active
            if SubData.system_data["system"].data["security"]["user_management_active"]:
                remove_acl_role("vehicle-<id>-access", payload["data"]["id"])
                remove_acl_role("vehicle-<id>-write-access", payload["data"]["id"])
            SubData.counter_all_data.remove_loadmanagement_prio_item(ComponentType.VEHICLE, payload["data"]["id"])
            Pub().pub("openWB/set/counter/get/loadmanagement_prios",
                      SubData.counter_all_data.data.get.loadmanagement_prios)
            pub_user_message(
                payload, connection_id,
                f'EV mit ID \'{payload["data"]["id"]}\' gelöscht.', MessageType.SUCCESS)
        else:
            pub_user_message(payload, connection_id,
                             "Vehicle mit ID 0 darf nicht gelöscht werden.", MessageType.ERROR)

    def sendDebug(self, connection_id: str, payload: dict) -> None:
        pub_user_message(payload, connection_id, "Systembericht wird erstellt...", MessageType.INFO)
        previous_log_level = SubData.system_data["system"].data["debug_level"]
        json_rsp = create_debug_log(payload["data"])
        Pub().pub("openWB/set/system/debug_level", previous_log_level)
        if json_rsp is not None:
            if json_rsp.get("error"):
                pub_user_message(payload, connection_id,
                                 f"Fehler: {json_rsp.get('message')}",
                                 MessageType.ERROR)
            elif json_rsp.get("status") == "created":
                pub_user_message(payload, connection_id,
                                 f"Neues Ticket {json_rsp.get('ticket_id')} erstellt.",
                                 MessageType.SUCCESS)
            elif json_rsp.get("status") == "updated":
                pub_user_message(payload, connection_id,
                                 f"Systembericht bestehendem Ticket {json_rsp.get('ticket_id')} hinzugefügt.",
                                 MessageType.SUCCESS)
        else:
            pub_user_message(payload, connection_id,
                             "Fehler beim Erstellen des Systemberichts.",
                             MessageType.ERROR)

    def getChargeLog(self, connection_id: str, payload: dict) -> None:
        Pub().pub(f'openWB/log/{connection_id}/data', get_log_data(payload["data"]), retain=False)

    def getDailyLog(self, connection_id: str, payload: dict) -> None:
        Pub().pub(f'openWB/log/daily/{payload["data"]["date"]}',
                  convert_legacy_units(get_daily_log(payload["data"]["date"])), retain=False)

    def getMonthlyLog(self, connection_id: str, payload: dict) -> None:
        Pub().pub(f'openWB/log/monthly/{payload["data"]["date"]}',
                  convert_legacy_units(get_monthly_log(payload["data"]["date"])), retain=False)

    def getYearlyLog(self, connection_id: str, payload: dict) -> None:
        Pub().pub(f'openWB/log/yearly/{payload["data"]["date"]}',
                  convert_legacy_units(get_yearly_log(payload["data"]["date"])), retain=False)

    def initCloud(self, connection_id: str, payload: dict) -> None:
        parent_file = Path(__file__).resolve().parents[2]
        result = run_command(
            ["php", "-f", str(parent_file / "runs" / "cloudRegister.php"), json.dumps(payload["data"])]
        )
        # exit status = 0 is success, std_out contains json: {"username", "password"}
        result_dict = json.loads(result)
        connect_payload = {
            "data": result_dict
        }
        connect_payload["data"]["partner"] = payload["data"]["partner"]
        self.connectCloud(connection_id, connect_payload)
        pub_user_message(payload, connection_id, "Verbindung zur Cloud wurde eingerichtet.", MessageType.SUCCESS)

    def connectCloud(self, connection_id: str, payload: dict) -> None:
        cloud_config = bridge.get_cloud_config()
        cloud_config["remote"]["username"] = payload["data"]["username"]
        cloud_config["remote"]["password"] = payload["data"]["password"]
        cloud_config["remote"]["prefix"] = payload["data"]["username"] + "/"
        cloud_config["access"]["partner"] = payload["data"]["partner"]
        self.addMqttBridge(connection_id, payload, cloud_config)
        pub_user_message(payload, connection_id, "Verbindung zur Cloud wurde angelegt.", MessageType.SUCCESS)

    def addMqttBridge(self, connection_id: str, payload: dict,
                      bridge_default: dict = bridge.get_default_config()) -> None:
        if ProcessBrokerBranch("system/mqtt/bridge/").check_mqtt_bridge_exists(bridge_default["name"]):
            pub_user_message(payload, connection_id, ('Es existiert bereits eine Brücke mit dem Namen '
                             f'{bridge_default["name"]}.'), MessageType.ERROR)
        else:
            new_id = self.max_id_mqtt_bridge + 1
            Pub().pub(f'openWB/set/system/mqtt/bridge/{new_id}', bridge_default)
            self.max_id_mqtt_bridge = self.max_id_mqtt_bridge + 1
            Pub().pub("openWB/set/command/max_id/mqtt_bridge", self.max_id_mqtt_bridge)
            pub_user_message(payload, connection_id,
                             f'Neue Brücke mit ID \'{new_id}\' hinzugefügt.', MessageType.SUCCESS)

    def removeMqttBridge(self, connection_id: str, payload: dict) -> None:
        if self.max_id_mqtt_bridge >= payload["data"]["bridge"]:
            Pub().pub(f'openWB/system/mqtt/bridge/{payload["data"]["bridge"]}', "")
            pub_user_message(payload, connection_id,
                             f'Bridge mit ID \'{payload["data"]["bridge"]}\' gelöscht.', MessageType.SUCCESS)
        else:
            log.error(payload, connection_id,
                      f'Die ID \'{payload["data"]["bridge"]}\' ist größer als die maximal vergebene '
                      f'ID \'{self.max_id_mqtt_bridge}\'.', MessageType.ERROR)

    def chargepointReboot(self, connection_id: str, payload: dict) -> None:
        pub.pub_single("openWB/set/command/primary/todo",
                       {"command": "systemReboot", "data": {}},
                       hostname=SubData.cp_data[f'cp{payload["data"]["chargepoint"]}'
                                                ].chargepoint.chargepoint_module.config.configuration.ip_address)

    def chargepointShutdown(self, connection_id: str, payload: dict) -> None:
        pub.pub_single("openWB/set/command/primary/todo",
                       {"command": "systemReboot", "data": {}},
                       hostname=SubData.cp_data[payload["data"]["chargepoint"]
                                                ].chargepoint.chargepoint_module.config.configuration.ip_address)

    def secondaryChargepointUpdate(self, payload: dict) -> None:
        pub.pub_single("openWB/set/command/primary/todo",
                       {"command": "systemUpdate", "data": {}},
                       hostname=SubData.cp_data[payload["data"]["chargepoint"]
                                                ].chargepoint.chargepoint_module.config.configuration.ip_address)

    def systemReboot(self, connection_id: str, payload: dict) -> None:
        pub_user_message(payload, connection_id, "Neustart wird ausgeführt.", MessageType.INFO)
        parent_file = Path(__file__).resolve().parents[2]
        run_command([str(parent_file / "runs" / "reboot.sh")])

    def systemShutdown(self, connection_id: str, payload: dict) -> None:
        pub_user_message(payload, connection_id, "openWB wird heruntergefahren.", MessageType.INFO)
        parent_file = Path(__file__).resolve().parents[2]
        run_command([str(parent_file / "runs" / "shutdown.sh")])

    def systemUpdate(self, connection_id: str, payload: dict) -> None:
        # Updates never reset data, even if a caller injects reset parameters.
        if "reset" in payload["data"]:
            pub_user_message(payload, connection_id,
                             "Ein Update darf keinen Werksreset anfordern. Update abgelehnt.", MessageType.ERROR)
            return
        self._request_version_change(connection_id, payload, downgrade=False)

    def systemDowngrade(self, connection_id: str, payload: dict) -> None:
        # Separate from normal updates. The UI checkbox prevents accidental requests;
        # it does not authorize them. With user management enabled, MQTT ACLs enforce
        # access, and the backend validates the downgrade target and reset request.
        self._request_version_change(connection_id, payload, downgrade=True)

    def _request_version_change(self, connection_id: str, payload: dict, *, downgrade: bool) -> None:
        log.info("Downgrade with factory reset requested" if downgrade else "Update requested")
        parent_file = Path(__file__).resolve().parents[2]
        request = payload["data"]
        branch = request.get("branch", SubData.system_data["system"].data["current_branch"])
        tag = request.get("tag", "*HEAD*")
        if not isinstance(branch, str) or not isinstance(tag, str):
            pub_user_message(payload, connection_id, "Ungültiges Update-Ziel.", MessageType.ERROR)
            return
        # Resolve the target before cloud backups or updates of other chargepoints.
        # The updater rechecks this same commit against the installed HEAD before checkout.
        try:
            plan = json.loads(run_command([
                str(parent_file / "runs" / "update_self.sh"), branch, tag, "--check"]))
        except (subprocess.CalledProcessError, ValueError) as error:
            if isinstance(error, subprocess.CalledProcessError) and error.returncode == VERSION_CHECK_BUSY:
                pub_user_message(payload, connection_id, "Ein Versionswechsel läuft bereits.", MessageType.INFO)
            else:
                pub_user_message(payload, connection_id,
                                 "Update-Ziel konnte nicht geprüft werden. Bitte Update-Protokoll prüfen.",
                                 MessageType.ERROR)
            return
        reset_required = plan["reset_required"]
        if reset_required and not downgrade:
            pub_user_message(
                payload, connection_id,
                "Update abgelehnt: Das Ziel ist kein neuerer Softwarestand. "
                "Ein Update führt niemals einen Werksreset aus. "
                "Ein Downgrade muss separat unter Entwicklungszweig ausdrücklich gewählt werden.",
                MessageType.ERROR)
            return
        if downgrade and not reset_required:
            pub_user_message(payload, connection_id,
                             "Kein Downgrade erforderlich. Bitte einen Versionswechsel ohne Reset wählen.",
                             MessageType.ERROR)
            return
        if downgrade and (
            request.get("reset") is not True or request.get("target_commit") != plan["commit"]
        ):
            pub_user_message(
                payload, connection_id,
                "Dieser Softwarestand ist älter oder nicht neuer als der installierte Stand. "
                "Ein Wechsel ist nur mit ausdrücklich bestätigtem Werksreset möglich. "
                "Bitte die Versionsliste aktualisieren und „Downgrade und zurücksetzen“ wählen.",
                MessageType.ERROR)
            return
        # notify system about running update, notify about end update in script
        Pub().pub("openWB/system/update_in_progress", True)
        if SubData.system_data["system"].data["backup_cloud"]["backup_before_update"]:
            try:
                self.createCloudBackup(connection_id, {})
            except Exception:
                pub_user_message(payload, connection_id,
                                 ("Fehler beim Erstellen der Cloud-Sicherung. Update abgebrochen! "
                                  "Bitte die Cloud-Konfiguration überprüfen! Die Option " +
                                  "Sicherung vor System Update kann unter Datenverwaltung deaktiviert werden."),
                                 MessageType.ERROR)
                log.exception("Fehler beim Erstellen der Cloud-Sicherung: ")
                Pub().pub("openWB/system/update_in_progress", False)
                return
        # A local destructive downgrade must never trigger implicit resets or
        # unrelated updates of secondary chargepoints.
        if (
            not downgrade and not SubData.general_data.data.extern and
            SubData.system_data["system"].data["secondary_auto_update"]
        ):
            for cp in SubData.cp_data.values():
                # if chargepoint is external_openwb and not the second CP of duo and version is Release
                if (
                    cp.chargepoint.chargepoint_module.config.type == 'external_openwb' and
                    cp.chargepoint.chargepoint_module.config.configuration.duo_num == 0 and
                    cp.chargepoint.data.get.current_branch == "Release"
                ):
                    sleep(2)
                    self.secondaryChargepointUpdate({"data": {"chargepoint": f"cp{cp.chargepoint.num}"}})
        pub_user_message(
            payload, connection_id,
            "Downgrade mit Werksreset wird vorbereitet." if downgrade else "Update gestartet.",
            MessageType.INFO)
        script = "prepare_downgrade.sh" if downgrade else "update_self.sh"
        arguments = [str(parent_file / "runs" / script), branch, plan["tag"] or "*HEAD*"]
        if downgrade:
            arguments.append(plan["commit"])
        else:
            arguments.extend(["--apply", plan["commit"]])
        try:
            run_command(arguments)
        except subprocess.CalledProcessError:
            Pub().pub("openWB/system/update_in_progress", False)
            if downgrade and VERSION_RESET_DROP_IN.is_file():
                pub_user_message(
                    payload, connection_id,
                    "Der Downgrade mit Werksreset ist weiterhin vorgemerkt und wird beim nächsten Start ausgeführt. "
                    "Die Vorbereitung wurde nicht vollständig abgeschlossen. Bitte Update-Protokoll prüfen.",
                    MessageType.WARNING)
                log.exception("Downgrade remains scheduled after preparation failed")
                return
            pub_user_message(
                payload, connection_id,
                "Versionswechsel abgebrochen. Das Ziel hat sich möglicherweise geändert oder "
                "ein anderer Versionswechsel läuft bereits. Bitte Versionsliste und Update-Protokoll prüfen.",
                MessageType.ERROR)
            log.exception("Versionswechsel fehlgeschlagen")

    def systemFetchVersions(self, connection_id: str, payload: dict) -> None:
        log.info("Fetch versions requested")
        pub_user_message(payload, connection_id, "Versionsliste wird aktualisiert...", MessageType.INFO)
        parent_file = Path(__file__).resolve().parents[2]
        run_command([str(parent_file / "runs" / "update_available_versions.sh")])
        pub_user_message(payload, connection_id, "Versionsliste erfolgreich aktualisiert.", MessageType.SUCCESS)

    def createBackup(self, connection_id: str, payload: dict) -> None:
        pub_user_message(payload, connection_id, "Sicherung wird erstellt...", MessageType.INFO)
        parent_file = Path(__file__).resolve().parents[2]
        try:
            result = run_command([
                str(parent_file / "runs" / "backup.sh"),
                "1" if "use_extended_filename" in payload["data"] and payload["data"]["use_extended_filename"] else "0"
            ], process_exception=False)
        except subprocess.CalledProcessError:
            pub_user_message(payload, connection_id,
                             "Fehler beim Erstellen der Sicherung. Bitte Logdatei prüfen.", MessageType.ERROR)
            return
        file_name = result.rstrip('\n')
        file_link = "/openWB/data/backup/" + file_name
        pub_user_message(payload, connection_id,
                         "Sicherung erfolgreich erstellt.<br />"
                         f'Jetzt <a href="{file_link}" target="_blank">herunterladen</a>.', MessageType.SUCCESS)

    def createCloudBackup(self, connection_id: str, payload: dict) -> None:
        if SubData.system_data["system"].backup_cloud is not None:
            pub_user_message(payload, connection_id, ("Sicherung wird erstellt. Dieser Vorgang kann je nach Umfang der "
                             "Logdaten und Upload-Geschwindigkeit des Cloud-Dienstes einige Zeit in Anspruch nehmen."),
                             MessageType.INFO)
            SubData.system_data["system"].create_backup_and_send_to_cloud()
            pub_user_message(payload, connection_id, "Sicherung erfolgreich erstellt.<br />", MessageType.SUCCESS)
        else:
            pub_user_message(payload, connection_id,
                             "Es ist keine Backup-Cloud konfiguriert.<br />", MessageType.WARNING)

    def restoreBackup(self, connection_id: str, payload: dict) -> None:
        parent_file = Path(__file__).resolve().parents[2]
        run_command([str(parent_file / "runs" / "prepare_restore.sh")])
        pub_user_message(payload, connection_id,
                         "Wiederherstellung wurde vorbereitet. openWB wird jetzt zum Abschluss neu gestartet.",
                         MessageType.INFO)
        self.systemReboot(connection_id, payload)

    # ToDo: move to module commands if implemented
    def requestMSALAuthCode(self, connection_id: str, payload: dict) -> None:
        ''' fordert einen Authentifizierungscode für MSAL (Microsoft Authentication Library)
        an um Onedrive Backup zu ermöglichen'''
        cloud_backup_config = SubData.system_data["system"].backup_cloud
        if cloud_backup_config is None:
            pub_user_message(payload, connection_id,
                             "Es ist keine Backup-Cloud konfiguriert. Bitte Konfiguration speichern "
                             "und erneut versuchen.<br />", MessageType.WARNING)
            return
        result = generateMSALAuthCode(cloud_backup_config.config)
        pub_user_message(payload, connection_id, result["message"], result["MessageType"])

    # ToDo: move to module commands if implemented
    def retrieveMSALTokens(self, connection_id: str, payload: dict) -> None:
        """ holt die Tokens für MSAL (Microsoft Authentication Library) um Onedrive Backup zu ermöglichen
        """
        cloud_backup_config = SubData.system_data["system"].backup_cloud
        if cloud_backup_config is None:
            pub_user_message(payload, connection_id,
                             "Es ist keine Backup-Cloud konfiguriert. Bitte Konfiguration speichern "
                             "und erneut versuchen.<br />", MessageType.WARNING)
            return
        result = retrieveMSALTokens(cloud_backup_config.config)
        pub_user_message(payload, connection_id, result["message"], result["MessageType"])

    def createEebusCert(self, connection_id: str, payload: dict) -> None:
        create_pub_cert_ski(payload["data"]["io_device"])

    def factoryReset(self, connection_id: str, payload: dict) -> None:
        Path(Path(__file__).resolve().parents[2] / 'data' / 'restore' / 'factory_reset').touch()
        pub_user_message(payload, connection_id,
                         ("Zurücksetzen auf Werkseinstellungen wurde vorbereitet."
                          " openWB wird jetzt zum Abschluss neu gestartet."),
                         MessageType.INFO)
        self.systemReboot(connection_id, payload)

    def dataMigration(self, connection_id: str, payload: dict) -> None:
        pub_user_message(payload, connection_id, "Datenübernahme gestartet.", MessageType.INFO)
        migrate_data = MigrateData(payload["data"])
        migrate_data.validate_ids()
        migrate_data.migrate()
        pub_user_message(payload, connection_id, "Datenübernahme abgeschlossen.", MessageType.SUCCESS)

    def removeCloudBridge(self, connection_id: str, payload: dict):
        received_id = ProcessBrokerBranch("system/mqtt/bridge/").get_cloud_id()
        if received_id:
            Pub().pub("openWB/set/command/removeMqttBridge/todo", {
                "command": "removeMqttBridge",
                "data": {
                    "bridge": int(received_id[0])
                }
            })

    def resetUserManagement(self, connection_id: str, payload: dict) -> None:
        log.info("User management reset requested!")
        parent_file = Path(__file__).resolve().parents[2]
        run_command([str(parent_file / "runs" / "reset_user_management.sh")])
        pub_user_message(payload, connection_id,
                         "Benutzerverwaltung wurde zurückgesetzt.",
                         MessageType.WARNING)

    def updateAdminPassword(self, connection_id: str, payload: dict) -> None:
        """ aktualisiert das Passwort des Admin-Benutzers im User-Management
        """
        log.warning("Admin password update requested!")
        mosquitto_ctrl_config_file = "/home/openwb/.config/mosquitto_ctrl"
        newPassword = str(payload['data']['newPassword']).strip()
        if newPassword is None or len(newPassword) == 0:
            pub_user_message(payload, connection_id,
                             "Das Admin-Passwort darf nicht leer sein.",
                             MessageType.ERROR)
            return
        with open(mosquitto_ctrl_config_file, "r") as file:
            lines = file.readlines()
        with open(mosquitto_ctrl_config_file, "w") as file:
            for line in lines:
                if line.startswith("-P "):
                    file.write(f"-P {payload['data']['newPassword']}\n")
                else:
                    file.write(line)
        pub_user_message(payload, connection_id,
                         "Admin-Passwort wurde erfolgreich aktualisiert.",
                         MessageType.SUCCESS)

    def createPasswordResetToken(self, connection_id: str, payload: dict) -> None:
        """ generiert ein Token zum Zurücksetzen eines Benutzer-Passworts
        """
        username = str(payload['data']['username']).strip()
        if username is None or len(username) == 0:
            pub_user_message(payload, connection_id,
                             "Der Benutzername darf nicht leer sein.",
                             MessageType.ERROR)
            return
        log.debug(f"Password reset token requested for user '{username}'")
        email = get_user_email(username)
        if email is not None:
            token, expires_at = generate_password_reset_token(username)
            send_password_reset_to_server(email, token, expires_at)
        else:
            log.warning(f"Password reset token requested for non-existing user '{username}' or user without email")
            sleep(randrange(5, 25) * 0.1)  # artificial delay to mitigate user enumeration
        pub_user_message(
            payload, connection_id,
            (f"Falls der Benutzername '{username}' existiert und eine E-Mail-Adresse hinterlegt ist, "
             "wurde ein Token zum Zurücksetzen des Passworts generiert.<br />"
             "Das Token ist eine Stunde lang gültig."),
            MessageType.SUCCESS)

    def resetUserPassword(self, connection_id: str, payload: dict) -> None:
        """ setzt das Passwort eines Benutzers zurück
        """
        username = str(payload['data']['username']).strip()
        token = str(payload['data']['token']).strip()
        new_password = str(payload['data']['newPassword']).strip()
        if username is None or len(username) == 0:
            pub_user_message(payload, connection_id,
                             "Der Benutzername darf nicht leer sein.",
                             MessageType.ERROR)
            return
        if token is None or len(token) == 0:
            pub_user_message(payload, connection_id,
                             "Der Token darf nicht leer sein.",
                             MessageType.ERROR)
            return
        if new_password is None or len(new_password) == 0:
            pub_user_message(payload, connection_id,
                             "Das neue Passwort darf nicht leer sein.",
                             MessageType.ERROR)
            return
        if verify_password_reset_token(username, token):
            if update_user_password(username, new_password):
                if username == "admin":
                    self.updateAdminPassword(connection_id, {
                        "data": {
                            "newPassword": new_password
                        }
                    })
                pub_user_message(
                    payload, connection_id,
                    f"Das Passwort für den Benutzer '{username}' wurde erfolgreich zurückgesetzt.",
                    MessageType.SUCCESS)
            else:
                pub_user_message(
                    payload, connection_id,
                    f"Der Passwort für Benutzer '{username}' konnte nicht zurückgesetzt werden!",
                    MessageType.ERROR)
        else:
            pub_user_message(
                payload, connection_id,
                "Der Token ist ungültig oder abgelaufen.",
                MessageType.ERROR)

    def addConsumer(self, connection_id: str, payload: dict) -> None:
        """ sendet das Topic, zu dem ein neues Device erstellt werden soll.
        """
        new_id = self.max_id_hierarchy + 1
        dev = importlib.import_module(f'.consumers.{payload["data"]["vendor"]}'
                                      f'.{payload["data"]["type"]}.consumer',
                                      "modules")
        consumer_default = asdict(dev.device_descriptor.configuration_factory())
        consumer_default["id"] = new_id
        default_usage = ConsumerUsage(consumer_default["usage"][0])
        try:
            evu_counter = SubData.counter_all_data.get_id_evu_counter()
            SubData.counter_all_data.hierarchy_add_item_below(
                new_id, ComponentType.CONSUMER, evu_counter)
            Pub().pub("openWB/set/counter/get/hierarchy", SubData.counter_all_data.data.get.hierarchy)
        except (TypeError, IndexError):
            pub_user_message(payload, connection_id,
                             "Bitte zuerst einen EVU-Zähler konfigurieren oder in den Steuerungsmodus 'secondary' "
                             "umschalten.",
                             MessageType.ERROR)
            return
        try:
            if SubData.counter_all_data.update_consumer_loadmanagement_prio(new_id, default_usage):
                Pub().pub("openWB/set/counter/get/loadmanagement_prios",
                          SubData.counter_all_data.data.get.loadmanagement_prios)
        except (TypeError, IndexError) as e:
            pub_user_message(payload, connection_id,
                             str(e),
                             MessageType.ERROR)
        Pub().pub(f'openWB/consumer/{new_id}/module', consumer_default)
        Pub().pub(f"openWB/consumer/{new_id}/config", asdict(ConsumerConfig()))
        {Pub().pub(f"openWB/consumer/{new_id}/get/"+k, v) for (k, v) in asdict(ConsumerGet()).items()}
        {Pub().pub(f"openWB/consumer/{new_id}/set/"+k, v) for (k, v) in asdict(ConsumerSet()).items()}
        Pub().pub(f"openWB/consumer/{new_id}/extra_meter", None)
        Pub().pub(f"openWB/consumer/{new_id}/usage", asdict(Usage(type=default_usage)))
        self.max_id_hierarchy = new_id
        Pub().pub("openWB/set/command/max_id/hierarchy", new_id)
        # add ACL roles for consumer access, if user management is active
        if SubData.system_data["system"].data["security"]["user_management_active"]:
            add_acl_role("consumer-<id>-access", new_id)
            if consumer_default["type"] == "mqtt":
                add_acl_role("consumer-<id>-write-access", new_id)
        pub_user_message(
            payload, connection_id,
            f'Neues Gerät vom Typ \'{payload["data"]["type"]}\' mit ID \'{new_id}\' hinzugefügt.',
            MessageType.SUCCESS)

    def removeConsumer(self, connection_id: str, payload: dict) -> None:
        """ löscht ein Ladepunkt.
        """
        if self.max_id_hierarchy < payload["data"]["consumer_id"]:
            pub_user_message(
                payload, connection_id,
                f'Die ID \'{payload["data"]["consumer_id"]}\' ist größer als die maximal vergebene '
                f'ID \'{self.max_id_hierarchy}\'.', MessageType.ERROR)
        consumer = SubData.consumer_data.get(f'consumer{payload["data"]["consumer_id"]}')
        if consumer is not None and getattr(consumer.data.module, "type", None) == "wallbox_socket":
            try:
                consumer.module.module_switch_off()
            except Exception:
                pub_user_message(
                    payload, connection_id,
                    "Wallbox-Steckdose konnte vor dem Löschen nicht ausgeschaltet werden",
                    MessageType.ERROR)
        ProcessBrokerBranch(f'consumer/{payload["data"]["consumer_id"]}/').remove_topics()
        SubData.counter_all_data.hierarchy_remove_item(payload["data"]["consumer_id"])
        Pub().pub("openWB/set/counter/get/hierarchy", SubData.counter_all_data.data.get.hierarchy)
        SubData.counter_all_data.remove_loadmanagement_prio_item(ComponentType.CONSUMER, payload["data"]["consumer_id"])
        Pub().pub("openWB/set/counter/get/loadmanagement_prios", SubData.counter_all_data.data.get.loadmanagement_prios)
        # remove ACL roles for consumer access, if user management is active
        if SubData.system_data["system"].data["security"]["user_management_active"]:
            remove_acl_role("consumer-<id>-access", payload["data"]["consumer_id"])
            remove_acl_role("consumer-<id>-write-access", payload["data"]["consumer_id"])
        pub_user_message(payload, connection_id,
                         f'Verbraucher mit ID \'{payload["data"]["consumer_id"]}\' gelöscht.', MessageType.SUCCESS)

    def addConsumerSchedulePlan(self, connection_id: str, payload: dict) -> None:
        """ sendet das Topic, zu dem ein neuer Zielladen-Plan erstellt werden soll.
        """
        usage = SubData.consumer_data[f'consumer{payload["data"]["consumer_id"]}'].data.usage
        # check if "payload" contains "data.copy"
        if "data" in payload and "copy" in payload["data"] and usage.scheduled_charging.plans is not None:
            for plan in usage.scheduled_charging.plans:
                if plan.id == payload["data"]["copy"]:
                    new_consumer_schedule_plan = copy.deepcopy(plan)
                    break
            new_consumer_schedule_plan.name = f'Kopie von {new_consumer_schedule_plan.name}'
        else:
            new_consumer_schedule_plan = ScheduledPlanConsumer()
        new_id = self.max_id_consumer_scheduled_plan + 1
        new_consumer_schedule_plan.id = new_id
        usage.scheduled_charging.plans.append(new_consumer_schedule_plan)
        self.max_id_consumer_scheduled_plan = new_id
        Pub().pub("openWB/set/command/max_id/consumer_scheduled_plan", new_id)
        Pub().pub(f'openWB/set/consumer/{payload["data"]["consumer_id"]}/usage', asdict(usage))
        pub_user_message(
            payload, connection_id,
            f'Neuer Zielladen-Plan mit ID \'{new_id}\' zu Verbraucher '
            f'\'{payload["data"]["consumer_id"]}\' hinzugefügt.',
            MessageType.SUCCESS)

    def removeConsumerSchedulePlan(self, connection_id: str, payload: dict) -> None:
        """ löscht einen Zielladen-Plan.
        """
        usage = SubData.consumer_data[f'consumer{payload["data"]["consumer_id"]}'].data.usage
        if self.max_id_consumer_scheduled_plan < payload["data"]["plan"]:
            log.error(
                payload, connection_id,
                f'Die ID \'{payload["data"]["plan"]}\' ist größer als die maximal vergebene '
                f'ID \'{self.max_id_consumer_scheduled_plan}\'.', MessageType.ERROR)
            return
        for plan in usage.scheduled_charging.plans:
            if plan.id == payload["data"]["plan"]:
                usage.scheduled_charging.plans.remove(plan)
                break
        Pub().pub(f'openWB/set/consumer/{payload["data"]["consumer_id"]}/usage', asdict(usage))
        pub_user_message(
            payload, connection_id,
            (f'Zielladen-Plan mit ID \'{payload["data"]["plan"]}\' von Verbraucher '
             f'\'{payload["data"]["consumer_id"]}\' gelöscht.'),
            MessageType.SUCCESS)

    def addConsumerTimePlan(self, connection_id: str, payload: dict) -> None:
        """ sendet das Topic, zu dem ein neuer Zeitladen-Plan erstellt werden soll.
        """
        usage = SubData.consumer_data[f'consumer{payload["data"]["consumer_id"]}'].data.usage
        # check if "payload" contains "data.copy"
        if "data" in payload and "copy" in payload["data"]:
            for plan in usage.time_charging.plans:
                if plan.id == payload["data"]["copy"]:
                    new_time_charging_plan = copy.deepcopy(plan)
                    break
            new_time_charging_plan.name = f'Kopie von {new_time_charging_plan.name}'
        else:
            new_time_charging_plan = TimeChargingPlanConsumer()
        new_id = self.max_id_consumer_time_plan + 1
        new_time_charging_plan.id = new_id
        usage.time_charging.plans.append(new_time_charging_plan)
        Pub().pub(f'openWB/set/consumer/{payload["data"]["consumer_id"]}/usage', asdict(usage))
        self.max_id_consumer_time_plan = new_id
        Pub().pub(
            "openWB/set/command/max_id/consumer_time_plan", new_id)
        pub_user_message(
            payload, connection_id,
            f'Neuer Zeitladen-Plan mit ID \'{new_id}\' zu Verbraucher '
            f'\'{payload["data"]["consumer_id"]}\' hinzugefügt.', MessageType.SUCCESS)

    def removeConsumerTimePlan(self, connection_id: str, payload: dict) -> None:
        """ löscht einen Zeitladen-Plan.
        """
        usage = SubData.consumer_data[f'consumer{payload["data"]["consumer_id"]}'].data.usage
        if self.max_id_consumer_time_plan < payload["data"]["plan"]:
            log.error(payload, connection_id, "Die ID ist größer als die maximal vergebene ID.",
                      MessageType.ERROR)
            return
        for plan in usage.time_charging.plans:
            if plan.id == payload["data"]["plan"]:
                usage.time_charging.plans.remove(plan)
                break
        Pub().pub(f'openWB/set/consumer/{payload["data"]["consumer_id"]}/usage', asdict(usage))
        pub_user_message(
            payload, connection_id,
            (f'Zeitladen-Plan mit ID \'{payload["data"]["plan"]}\' zu Verbraucher '
             f'\'{payload["data"]["consumer_id"]}\' gelöscht.'),
            MessageType.SUCCESS)


class ErrorHandlingContext:
    def __init__(self, payload: dict, connection_id: str):
        self.payload = payload
        self.connection_id = connection_id

    def __enter__(self):
        return None

    def __exit__(self, exception_type, exception, exception_traceback) -> bool:
        if isinstance(exception, subprocess.CalledProcessError):
            pub_user_message(self.payload, self.connection_id,
                             (f'Fehler-Status: {exception.returncode}<br />Meldung: '
                              f'{exception.stderr if exception.stderr else ""} '
                              f'{exception.output if exception.output else ""}'),
                             MessageType.ERROR)
            return True
        elif isinstance(exception, Exception):
            pub_user_message(self.payload, self.connection_id,
                             f'Es ist ein interner Fehler aufgetreten: {exception}', MessageType.ERROR)
            log.error({traceback.format_exc()})
            return True
        else:
            return False


class CompleteCommandContext:
    def __init__(self, event_command_completed: Event):
        self.event_command_completed = event_command_completed

    def __enter__(self):
        """Beim Aufruf der Methode wird auf das Setzen des Events gewartet und dann zurückgesetzt."""
        self.event_command_completed.wait()
        self.event_command_completed.clear()
        return None

    def __exit__(self, exception_type, exception, exception_traceback) -> bool:
        """ Als letztes Topic wird command_completed gesendet. Wenn dies in der subdata empfangen wird, wird das
        Event gesetzt. Der nächste Befehl wartet in der Enter-Methode auf das Setzen des Events."""
        Pub().pub("openWB/set/command/command_completed", True)
        return True


class ProcessBrokerBranch:
    def __init__(self, topic_str: str) -> None:
        self.topic_str = topic_str

    def get_payload(self):
        self.payload: str
        BrokerClient("processBrokerBranch", self.on_connect, self.__get_payload).start_finite_loop()
        return json.loads(self.payload)

    def remove_topics(self):
        """ löscht einen Topic-Zweig auf dem Broker. Payload "" löscht nur ein einzelnes Topic.
        """
        BrokerClient("processBrokerBranch", self.on_connect, self.__on_message_rm).start_finite_loop()

    def get_max_id(self) -> Dict[str, str]:
        try:
            self.received_topics = {}
            BrokerClient("processBrokerBranch", self.on_connect, self.__on_message_max_id).start_finite_loop()
            return self.received_topics
        except Exception:
            log.exception("Fehler im Command-Modul")
            return {}

    def check_mqtt_bridge_exists(self, name: str) -> bool:
        try:
            self.name = name
            self.mqtt_bridge_exists = False
            BrokerClient("processBrokerBranch", self.on_connect,
                         self.__on_message_mqtt_bridge_exists).start_finite_loop()
            return self.mqtt_bridge_exists
        except Exception:
            log.exception("Fehler im Command-Modul")
            return self.mqtt_bridge_exists

    def get_cloud_id(self):
        try:
            self.ids = []
            BrokerClient("processBrokerBranch", self.on_connect, self.__on_message_cloud_id).start_finite_loop()
            return self.ids
        except Exception:
            log.exception("Fehler im Command-Modul")
            return []

    def on_connect(self,
                   client: mqtt.Client,
                   userdata: Any,
                   flags: mqtt.ConnectFlags,
                   reason_code: ReasonCode,
                   properties: Optional[Properties]) -> None:
        """ connect to broker and subscribe to set topics
        """
        client.subscribe(f'openWB/{self.topic_str}#', 2)
        client.subscribe(f'openWB/set/{self.topic_str}#', 2)

    def __on_message_rm(self, client, userdata, msg):
        try:
            if decode_payload(msg.payload) != '':
                log.debug(f'Gelöschtes Topic: {msg.topic}')
                Pub().pub(msg.topic, "")
                if "openWB/system/device/" in msg.topic and "component" in msg.topic and "config" in msg.topic:
                    payload = decode_payload(msg.payload)
                    topic = type_to_topic_mapping(payload["type"])
                    SubData.counter_all_data.hierarchy_remove_item(payload["id"])
                    Pub().pub("openWB/set/counter/get/hierarchy", SubData.counter_all_data.data.get.hierarchy)
                    client.subscribe(f'openWB/{topic}/{payload["id"]}/#', 2)
                elif re.search("openWB/chargepoint/[0-9]+/config$", msg.topic) is not None:
                    payload = decode_payload(msg.payload)
                    if payload["type"] == "external_openwb":
                        pub_single(
                            f'openWB/set/internal_chargepoint/{payload["configuration"]["duo_num"]}/data/parent_cp',
                            None,
                            hostname=payload["configuration"]["ip_address"])
                elif re.search("openWB/chargepoint/template/[0-9]+$", msg.topic) is not None:
                    for cp in SubData.cp_data.values():
                        if cp.chargepoint.data.config.template == int(msg.topic.split("/")[-1]):
                            Pub().pub(f'openWB/set/chargepoint/{cp.chargepoint.num}/config/template', 0)
                elif re.search("openWB/vehicle/template/charge_template/[0-9]+$", msg.topic) is not None:
                    for vehicle in SubData.ev_data.values():
                        if vehicle.data.charge_template == int(msg.topic.split("/")[-1]):
                            Pub().pub(f'openWB/set/vehicle/{vehicle.num}/charge_template', 0)
                elif re.search("openWB/vehicle/template/ev_template/[0-9]+$", msg.topic) is not None:
                    for vehicle in SubData.ev_data.values():
                        if vehicle.data.ev_template == int(msg.topic.split("/")[-1]):
                            Pub().pub(f'openWB/set/vehicle/{vehicle.num}/ev_template', 0)
        except Exception:
            log.exception("Fehler in ProcessBrokerBranch")

    def __on_message_max_id(self, client, userdata, msg):
        try:
            self.received_topics.update({msg.topic: decode_payload(msg.payload)})
        except Exception:
            log.exception("Fehler in ProcessBrokerBranch")

    def __get_payload(self, client, userdata, msg):
        try:
            self.payload = msg.payload
        except Exception:
            log.exception("Fehler in ProcessBrokerBranch")

    def __on_message_mqtt_bridge_exists(self, client, userdata, msg):
        try:
            if decode_payload(msg.payload)["name"] == self.name:
                self.mqtt_bridge_exists = True
        except Exception:
            log.exception("Fehler in ProcessBrokerBranch")

    def __on_message_cloud_id(self, client, userdata, msg):
        try:
            if decode_payload(msg.payload)['remote']['is_openwb_cloud']:
                id = msg.topic.replace("openWB/"+self.topic_str, "")
                self.ids.append(id)
        except Exception:
            log.exception("Fehler in ProcessBrokerBranch")
