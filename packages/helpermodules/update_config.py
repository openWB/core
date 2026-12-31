from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
import copy
import datetime
import glob
import importlib
import json
import logging
from pathlib import Path
import re
import time
import sys
import subprocess
from typing import List, Optional, Any
from paho.mqtt.client import Client as MqttClient, MQTTMessage, ConnectFlags
from paho.mqtt.properties import Properties
from paho.mqtt.reasoncodes import ReasonCode

from control.chargemode import Chargemode
from control.consumer.consumer_data import ResetChargemode
from control.consumer.usage import NOT_CONTROLLED
from control.limiting_value import LoadmanagementLimit

from control.chargepoint.chargepoint_template import get_chargepoint_template_default
from helpermodules import timecheck
from helpermodules import hardware_configuration
from helpermodules import pub
from helpermodules.broker import BrokerClient
from helpermodules.abstract_plans import FrequencyDate, Limit
from helpermodules.constants import DEFAULT_COLORS, NO_ERROR
from helpermodules.hardware_configuration import (
    get_hardware_configuration_setting,
    update_hardware_configuration,
    get_serial_number
)
from helpermodules.measurement_logging.process_log import get_default_charge_log_columns, get_totals
from helpermodules.measurement_logging.write_log import get_names
from helpermodules.messaging import MessageType, pub_system_message
from helpermodules.mosquitto_dynsec.role_handler import add_acl_role, remove_acl_role
from helpermodules.pub import Pub
from helpermodules.utils.json_file_handler import write_and_check
from helpermodules.utils.run_command import run_command
from helpermodules.utils.topic_parser import decode_payload, get_index, get_second_index
from control.counter_all import counter_all, counter_all_data
from control.bat_all import BatConsiderationMode
from control.chargepoint.charging_type import ChargingType
from control.chargepoint.chargepoint_data import get_ocpp_config_default
from control.counter import get_counter_default_config, CounterMode
from control.ev.charge_template import EcoCharging, get_charge_template_default
from control.ev import ev
from control.ev.ev_template import EvTemplateData
from control.general import ChargemodeConfigSurplusVehicle, Prices
from control.optional_data import OcppConfig
from dataclass_utils import asdict, dataclass_from_dict
from modules.common.abstract_vehicle import GeneralVehicleConfig
from modules.common.component_type import ComponentType
from modules.devices.e3dc.e3dc.config import E3dcInverterConfiguration
from modules.devices.fronius.fronius_http_api.config import FroniusInverterConfiguration
from modules.devices.fronius.fronius_sunspec.config import FroniusSunspecInverterConfiguration
from modules.devices.rct.rct.config import RctInverterConfiguration
from modules.devices.sungrow.sungrow_sh.version import Version
from modules.electricity_pricing.bat_prices.fixed_hours.config import FixedHoursBatPrice
from modules.electricity_pricing.cp_prices.fixed_hours.config import FixedHoursCpPrice
from modules.electricity_pricing.feed_in_prices.fixed_hours.config import FixedHoursFeedInPrice
from modules.electricity_pricing.pv_prices.fixed_hours.config import FixedHoursPvPrice
from modules.electricity_pricing.timebased_tariffs.fixed_hours.config import FixedHoursTariffConfiguration
from modules.display_themes.native.config import NativeDisplayTheme
from modules.io_actions.controllable_consumers.ripple_control_receiver.config import RippleControlReceiverSetup
from modules.web_themes.koala.config import KoalaWebTheme
from modules.devices.good_we.good_we.version import GoodWeVersion

log = logging.getLogger(__name__)

NO_MODULE = {"type": None, "configuration": {}}


class UpdateConfig:

    DATASTORE_VERSION = 173

    valid_topic = [
        "^openWB/bat/config/bat_control_activated$",
        "^openWB/bat/config/power_limit_mode$",
        "^openWB/bat/config/power_limit_condition$",
        "^openWB/bat/config/bat_control_min_soc$",
        "^openWB/bat/config/bat_control_max_soc$",
        "^openWB/bat/config/manual_mode$",
        "^openWB/bat/config/price_limit_activated$",
        "^openWB/bat/config/price_limit$",
        "^openWB/bat/config/price_charge_activated$",
        "^openWB/bat/config/charge_limit$",
        "^openWB/bat/[0-9]+/config/max_power$",
        "^openWB/bat/[0-9]+/get/max_charge_power$",
        "^openWB/bat/[0-9]+/get/max_discharge_power$",
        "^openWB/bat/[0-9]+/get/state_str$",

        "^openWB/bat/config/configured$",
        "^openWB/bat/set/charging_power_left$",
        "^openWB/bat/set/regulate_up$",
        "^openWB/bat/get/fault_state$",
        "^openWB/bat/get/fault_str$",
        "^openWB/bat/get/power_limit_controllable$",
        "^openWB/bat/get/soc$",
        "^openWB/bat/get/power$",
        "^openWB/bat/get/imported$",
        "^openWB/bat/get/exported$",
        "^openWB/bat/get/daily_exported$",
        "^openWB/bat/get/daily_imported$",
        "^openWB/bat/[0-9]+/get/soc$",
        "^openWB/bat/[0-9]+/get/power$",
        "^openWB/bat/[0-9]+/get/imported$",
        "^openWB/bat/[0-9]+/get/exported$",
        "^openWB/bat/[0-9]+/get/daily_exported$",
        "^openWB/bat/[0-9]+/get/daily_imported$",
        "^openWB/bat/[0-9]+/get/fault_state$",
        "^openWB/bat/[0-9]+/get/fault_str$",
        "^openWB/bat/[0-9]+/get/power_limit_controllable$",
        "^openWB/bat/[0-9]+/set/power_limit$",
        "^openWB/bat/[0-9]+/set/evu_power$",

        "^openWB/chargepoint/get/power$",
        "^openWB/chargepoint/get/exported$",
        "^openWB/chargepoint/get/imported$",
        "^openWB/chargepoint/get/daily_exported$",
        "^openWB/chargepoint/get/daily_imported$",
        "^openWB/chargepoint/template/[0-9]+$",
        "^openWB/chargepoint/template/[0-9]+/autolock/[0-9]+$",  # OBSOLET seit 2.1.8
        "^openWB/chargepoint/[0-9]+/config$",
        "^openWB/chargepoint/[0-9]+/control_parameter/chargemode$",
        "^openWB/chargepoint/[0-9]+/control_parameter/current_plan$",
        "^openWB/chargepoint/[0-9]+/control_parameter/failed_phase_switches$",
        "^openWB/chargepoint/[0-9]+/control_parameter/imported_at_plan_start$",
        "^openWB/chargepoint/[0-9]+/control_parameter/imported_instant_charging$",
        "^openWB/chargepoint/[0-9]+/control_parameter/limit$",
        "^openWB/chargepoint/[0-9]+/control_parameter/min_current$",
        "^openWB/chargepoint/[0-9]+/control_parameter/phases$",
        "^openWB/chargepoint/[0-9]+/control_parameter/prio$",
        "^openWB/chargepoint/[0-9]+/control_parameter/required_current$",
        "^openWB/chargepoint/[0-9]+/control_parameter/required_currents$",
        "^openWB/chargepoint/[0-9]+/control_parameter/state$",
        "^openWB/chargepoint/[0-9]+/control_parameter/submode$",
        "^openWB/chargepoint/[0-9]+/control_parameter/template_phases$",
        "^openWB/chargepoint/[0-9]+/control_parameter/timestamp_charge_start$",
        "^openWB/chargepoint/[0-9]+/control_parameter/timestamp_chargemode_changed$",
        "^openWB/chargepoint/[0-9]+/control_parameter/timestamp_last_phase_switch$",
        "^openWB/chargepoint/[0-9]+/control_parameter/timestamp_switch_on_off$",
        "^openWB/chargepoint/[0-9]+/control_parameter/timestamp_last_cp_retry$",
        "^openWB/chargepoint/[0-9]+/get/charge_state$",
        "^openWB/chargepoint/[0-9]+/get/currents$",
        "^openWB/chargepoint/[0-9]+/get/current_branch$",
        "^openWB/chargepoint/[0-9]+/get/current_commit$",
        "^openWB/chargepoint/[0-9]+/get/error_timestamp$",
        "^openWB/chargepoint/[0-9]+/get/evse_current$",
        "^openWB/chargepoint/[0-9]+/get/fault_state$",
        "^openWB/chargepoint/[0-9]+/get/fault_str$",
        "^openWB/chargepoint/[0-9]+/get/frequency$",
        "^openWB/chargepoint/[0-9]+/get/max_evse_current$",
        "^openWB/chargepoint/[0-9]+/get/plug_state$",
        "^openWB/chargepoint/[0-9]+/get/phases_in_use$",
        "^openWB/chargepoint/[0-9]+/get/exported$",
        "^openWB/chargepoint/[0-9]+/get/imported$",
        "^openWB/chargepoint/[0-9]+/get/daily_exported$",
        "^openWB/chargepoint/[0-9]+/get/daily_imported$",
        "^openWB/chargepoint/[0-9]+/get/power$",
        "^openWB/chargepoint/[0-9]+/get/powers$",
        "^openWB/chargepoint/[0-9]+/get/power_factors$",
        "^openWB/chargepoint/[0-9]+/get/vehicle_id$",
        "^openWB/chargepoint/[0-9]+/get/version$",
        "^openWB/chargepoint/[0-9]+/get/voltages$",
        "^openWB/chargepoint/[0-9]+/get/serial_number$",
        "^openWB/chargepoint/[0-9]+/get/soc$",
        "^openWB/chargepoint/[0-9]+/get/soc_timestamp$",
        "^openWB/chargepoint/[0-9]+/get/simulation$",
        "^openWB/chargepoint/[0-9]+/get/state_str$",
        "^openWB/chargepoint/[0-9]+/get/connected_vehicle/soc$",
        "^openWB/chargepoint/[0-9]+/get/connected_vehicle/info$",
        "^openWB/chargepoint/[0-9]+/get/connected_vehicle/config$",
        "^openWB/chargepoint/[0-9]+/get/rfid$",
        "^openWB/chargepoint/[0-9]+/get/rfid_timestamp$",
        "^openWB/chargepoint/[0-9]+/get/ocpp/availability$",
        "^openWB/chargepoint/[0-9]+/get/ocpp/authorization_flow_status$",
        "^openWB/chargepoint/[0-9]+/get/ocpp/backend_message$",
        "^openWB/chargepoint/[0-9]+/get/ocpp/remote_start$",
        "^openWB/chargepoint/[0-9]+/get/ocpp/config$",
        "^openWB/chargepoint/[0-9]+/get/ocpp/last_connection_settings$",
        "^openWB/chargepoint/[0-9]+/get/ocpp/pending_availability$",
        "^openWB/chargepoint/[0-9]+/get/ocpp/pending_transactions$",
        "^openWB/chargepoint/[0-9]+/get/ocpp/previous_chargebox_id$",
        "^openWB/chargepoint/[0-9]+/get/ocpp/remote_stop$",
        "^openWB/chargepoint/[0-9]+/get/ocpp/reset$",
        "^openWB/chargepoint/[0-9]+/get/ocpp/rfid_stop$",
        "^openWB/chargepoint/[0-9]+/get/ocpp/tag_accepted$",
        "^openWB/chargepoint/[0-9]+/get/ocpp/transaction_id$",
        "^openWB/chargepoint/[0-9]+/get/ocpp/transaction_id_tag$",
        "^openWB/chargepoint/[0-9]+/get/ocpp/unlock_stop$",
        "^openWB/chargepoint/[0-9]+/set/charge_template$",
        "^openWB/chargepoint/[0-9]+/set/current$",
        "^openWB/chargepoint/[0-9]+/set/manual_lock$",
        "^openWB/chargepoint/[0-9]+/set/charge_state_prev$",
        "^openWB/chargepoint/[0-9]+/set/plug_state_prev$",
        "^openWB/chargepoint/[0-9]+/set/plug_time$",
        "^openWB/chargepoint/[0-9]+/set/rfid$",
        "^openWB/chargepoint/[0-9]+/set/rfid_timestamp$",
        "^openWB/chargepoint/[0-9]+/set/ocpp_rfid_since$",
        "^openWB/chargepoint/[0-9]+/set/log$",
        "^openWB/chargepoint/[0-9]+/set/phases_to_use$",
        "^openWB/chargepoint/[0-9]+/set/ocpp_transaction_active$",

        "^openWB/command/max_id/autolock_plan$",
        "^openWB/command/max_id/charge_template$",
        "^openWB/command/max_id/charge_template_scheduled_plan$",
        "^openWB/command/max_id/charge_template_time_charging_plan$",
        "^openWB/command/max_id/consumer_scheduled_plan$",
        "^openWB/command/max_id/consumer_time_plan$",
        "^openWB/command/max_id/chargepoint_template$",
        "^openWB/command/max_id/device$",
        "^openWB/command/max_id/ev_template$",
        "^openWB/command/max_id/hierarchy$",
        "^openWB/command/max_id/io_action$",
        "^openWB/command/max_id/io_device$",
        "^openWB/command/max_id/mqtt_bridge$",
        "^openWB/command/max_id/vehicle$",
        "^openWB/command/[A-Za-z0-9_]+/error$",
        "^openWB/command/todo$",

        "^openWB/consumer/get/power$",
        "^openWB/consumer/get/exported$",
        "^openWB/consumer/get/imported$",
        "^openWB/consumer/get/daily_exported$",
        "^openWB/consumer/get/daily_imported$",
        "^openWB/consumer/get/fault_state$",
        "^openWB/consumer/get/fault_str$",
        "^openWB/consumer/[0-9]+/module$",
        "^openWB/consumer/[0-9]+/config$",
        "^openWB/consumer/[0-9]+/config/is_home_consumption_consumer$",
        "^openWB/consumer/[0-9]+/extra_meter$",
        "^openWB/consumer/[0-9]+/usage$",
        "^openWB/consumer/[0-9]+/control_parameter/chargemode$",
        "^openWB/consumer/[0-9]+/control_parameter/current_plan$",
        "^openWB/consumer/[0-9]+/control_parameter/failed_phase_switches$",
        "^openWB/consumer/[0-9]+/control_parameter/limit$",
        "^openWB/consumer/[0-9]+/control_parameter/min_current$",
        "^openWB/consumer/[0-9]+/control_parameter/phases$",
        "^openWB/consumer/[0-9]+/control_parameter/required_current$",
        "^openWB/consumer/[0-9]+/control_parameter/state$",
        "^openWB/consumer/[0-9]+/control_parameter/submode$",
        "^openWB/consumer/[0-9]+/control_parameter/template_phases$",
        "^openWB/consumer/[0-9]+/control_parameter/timestamp_charge_start$",
        "^openWB/consumer/[0-9]+/control_parameter/timestamp_last_cp_retry$",
        "^openWB/consumer/[0-9]+/control_parameter/timestamp_chargemode_changed$",
        "^openWB/consumer/[0-9]+/control_parameter/timestamp_last_phase_switch$",
        "^openWB/consumer/[0-9]+/control_parameter/timestamp_phase_switch_buffer_start$",
        "^openWB/consumer/[0-9]+/control_parameter/timestamp_switch_on_off$",
        "^openWB/consumer/[0-9]+/get/charge_state$",
        "^openWB/consumer/[0-9]+/get/currents$",
        "^openWB/consumer/[0-9]+/get/rfid$",
        "^openWB/consumer/[0-9]+/get/rfid_timestamp$",
        "^openWB/consumer/[0-9]+/set/rfid$",
        "^openWB/consumer/[0-9]+/set/rfid_timestamp$",
        "^openWB/consumer/[0-9]+/set/rfid_power_end$",
        "^openWB/consumer/[0-9]+/set/rfid_power_seen$",
        "^openWB/consumer/[0-9]+/get/exported$",
        "^openWB/consumer/[0-9]+/get/fault_state$",
        "^openWB/consumer/[0-9]+/get/fault_str$",
        "^openWB/consumer/[0-9]+/get/imported$",
        "^openWB/consumer/[0-9]+/get/daily_exported$",
        "^openWB/consumer/[0-9]+/get/daily_imported$",
        "^openWB/consumer/[0-9]+/get/plug_state$",
        "^openWB/consumer/[0-9]+/get/powers$",
        "^openWB/consumer/[0-9]+/get/power$",
        "^openWB/consumer/[0-9]+/get/set_power$",
        "^openWB/consumer/[0-9]+/get/state$",
        "^openWB/consumer/[0-9]+/get/state_str$",
        "^openWB/consumer/[0-9]+/get/temperatures$",
        "^openWB/consumer/[0-9]+/get/voltages$",
        "^openWB/consumer/[0-9]+/set/current$",
        "^openWB/consumer/[0-9]+/set/on_time$",
        "^openWB/consumer/[0-9]+/set/phases_to_use$",
        "^openWB/consumer/[0-9]+/set/plug_time$",
        "^openWB/consumer/[0-9]+/set/timestamp_last_current_set$",
        "^openWB/consumer/[0-9]+/set/timestamp_wrote_last_on_time$",
        "^openWB/consumer/[0-9]+/set/wait_for_start_state$",

        "^openWB/counter/config/consider_less_charging$",
        "^openWB/counter/get/hierarchy$",
        "^openWB/counter/get/loadmanagement_prios$",
        "^openWB/counter/set/disengageable_smarthome_power$",
        "^openWB/counter/set/imported_home_consumption$",
        "^openWB/counter/set/invalid_home_consumption$",
        "^openWB/counter/set/home_consumption$",
        "^openWB/counter/set/not_in_home_consumption$",
        "^openWB/counter/set/unmeasured_home_consumption$",
        "^openWB/counter/set/daily_yield_home_consumption$",
        "^openWB/counter/set/simulation$",
        "^openWB/counter/[0-9]+/get/voltages$",
        "^openWB/counter/[0-9]+/get/local_power$",
        "^openWB/counter/[0-9]+/get/power$",
        "^openWB/counter/[0-9]+/get/currents$",
        "^openWB/counter/[0-9]+/get/powers$",
        "^openWB/counter/[0-9]+/get/power_factors$",
        "^openWB/counter/[0-9]+/get/fault_state$",
        "^openWB/counter/[0-9]+/get/fault_str$",
        "^openWB/counter/[0-9]+/get/frequency$",
        "^openWB/counter/[0-9]+/get/daily_exported$",
        "^openWB/counter/[0-9]+/get/daily_imported$",
        "^openWB/counter/[0-9]+/get/imported$",
        "^openWB/counter/[0-9]+/get/exported$",
        "^openWB/counter/[0-9]+/set/consumption_left$",
        "^openWB/counter/[0-9]+/set/error_timer$",
        "^openWB/counter/[0-9]+/set/released_surplus$",
        "^openWB/counter/[0-9]+/set/reserved_surplus$",
        "^openWB/counter/[0-9]+/config/max_power_errorcase$",
        "^openWB/counter/[0-9]+/config/max_currents$",
        "^openWB/counter/[0-9]+/config/max_total_power$",
        "^openWB/counter/[0-9]+/config/is_home_consumption_counter$",

        "^openWB/general/allow_unencrypted_access$",
        "^openWB/general/extern$",
        "^openWB/general/extern_display_mode$",
        "^openWB/general/charge_log_data_config$",
        "^openWB/general/control_interval$",
        "^openWB/general/grid_protection_configured$",
        "^openWB/general/grid_protection_active$",
        "^openWB/general/http_api$",
        "^openWB/general/modbus_control$",
        "^openWB/general/grid_protection_timestamp$",
        "^openWB/general/grid_protection_random_stop$",
        "^openWB/general/legacy_smarthome_active$",
        "^openWB/general/range_unit$",
        "^openWB/general/temporary_charge_templates_active$",
        "^openWB/general/chargemode_config/unbalanced_load_limit$",
        "^openWB/general/chargemode_config/unbalanced_load$",
        "^openWB/general/chargemode_config/surplus/feed_in_limit$",
        "^openWB/general/chargemode_config/bat/mode$",
        "^openWB/general/chargemode_config/surplus/feed_in_yield$",
        "^openWB/general/chargemode_config/surplus/vehicle/switch_on_threshold$",
        "^openWB/general/chargemode_config/surplus/vehicle/switch_on_delay$",
        "^openWB/general/chargemode_config/surplus/vehicle/switch_off_threshold$",
        "^openWB/general/chargemode_config/surplus/vehicle/switch_off_delay$",
        "^openWB/general/chargemode_config/surplus/vehicle/phase_switch_delay$",
        "^openWB/general/chargemode_config/surplus/control_range$",
        "^openWB/general/chargemode_config/bat/min_soc$",
        "^openWB/general/chargemode_config/bat/max_soc$",
        "^openWB/general/chargemode_config/bat/power_discharge$",
        "^openWB/general/chargemode_config/bat/power_discharge_active$",
        "^openWB/general/chargemode_config/bat/power_reserve$",
        "^openWB/general/chargemode_config/bat/power_reserve_active$",
        "^openWB/general/chargemode_config/surplus/vehicle/retry_failed_phase_switches$",
        "^openWB/general/chargemode_config/surplus/consumer/switch_on_delay$",
        "^openWB/general/chargemode_config/surplus/consumer/switch_off_delay$",
        "^openWB/general/chargemode_config/surplus/consumer/switch_off_threshold$",
        # obsolet, Daten hieraus müssen nach prices/ überführt werden
        "^openWB/general/price_kwh$",
        "^openWB/general/prices/cost_mode$",
        "^openWB/general/prices/fixed_price$",
        "^openWB/general/web_theme$",

        "^openWB/graph/config/duration$",
        "^openWB/graph/alllivevaluesJson",
        "^openWB/graph/lastlivevaluesJson$",

        "^openWB/internal_chargepoint/global_data$",
        "^openWB/internal_chargepoint/[0-1]/data/cp_interruption_duration$",
        "^openWB/internal_chargepoint/[0-1]/data/set_current$",
        "^openWB/internal_chargepoint/[0-1]/data/phases_to_use$",
        "^openWB/internal_chargepoint/[0-1]/data/parent_cp$",
        "^openWB/internal_chargepoint/[0-1]/get/charge_state$",
        "^openWB/internal_chargepoint/[0-1]/get/currents$",
        "^openWB/internal_chargepoint/[0-1]/get/current_branch$",
        "^openWB/internal_chargepoint/[0-1]/get/current_commit$",
        "^openWB/internal_chargepoint/[0-1]/get/error_timestamp$",
        "^openWB/internal_chargepoint/[0-1]/get/evse_current$",
        "^openWB/internal_chargepoint/[0-1]/get/fault_state$",
        "^openWB/internal_chargepoint/[0-1]/get/fault_str$",
        "^openWB/internal_chargepoint/[0-1]/get/frequency$",
        "^openWB/internal_chargepoint/[0-1]/get/max_evse_current$",
        "^openWB/internal_chargepoint/[0-1]/get/plug_state$",
        "^openWB/internal_chargepoint/[0-1]/get/phases_in_use$",
        "^openWB/internal_chargepoint/[0-1]/get/exported$",
        "^openWB/internal_chargepoint/[0-1]/get/imported$",
        "^openWB/internal_chargepoint/[0-1]/get/power$",
        "^openWB/internal_chargepoint/[0-1]/get/powers$",
        "^openWB/internal_chargepoint/[0-1]/get/power_factors$",
        "^openWB/internal_chargepoint/[0-1]/get/vehicle_id$",
        "^openWB/internal_chargepoint/[0-1]/get/version$",
        "^openWB/internal_chargepoint/[0-1]/get/voltages$",
        "^openWB/internal_chargepoint/[0-1]/get/serial_number$",
        "^openWB/internal_chargepoint/[0-1]/get/soc$",
        "^openWB/internal_chargepoint/[0-1]/get/soc_timestamp$",
        "^openWB/internal_chargepoint/[0-1]/get/simulation$",
        "^openWB/internal_chargepoint/[0-1]/get/state_str$",
        "^openWB/internal_chargepoint/[0-1]/get/rfid$",
        "^openWB/internal_chargepoint/[0-1]/get/rfid_timestamp$",
        "^openWB/internal_chargepoint/[0-1]/get/unlock_blocked$",

        "^openWB/internal_socket/data/set_state$",
        "^openWB/internal_socket/data/detected$",
        "^openWB/internal_socket/data/last_tag$",
        "^openWB/internal_socket/get/state$",
        "^openWB/internal_socket/get/rfid$",
        "^openWB/internal_socket/get/power$",
        "^openWB/internal_socket/get/imported$",
        "^openWB/internal_socket/get/exported$",
        "^openWB/internal_socket/get/currents$",
        "^openWB/internal_socket/get/voltages$",
        "^openWB/internal_socket/get/powers$",
        "^openWB/internal_socket/get/fault_state$",
        "^openWB/internal_socket/get/fault_str$",
        "^openWB/internal_socket/get/error_timestamp$",

        "^openWB/io/action/[0-9]+/config$",
        "^openWB/io/action/[0-9]+/timestamp$",
        "^openWB/io/states/[0-9]+/get/analog_input$",
        "^openWB/io/states/[0-9]+/get/analog_output$",
        "^openWB/io/states/[0-9]+/get/digital_input$",
        "^openWB/io/states/[0-9]+/get/digital_output$",
        "^openWB/io/states/[0-9]+/get/fault_state$",
        "^openWB/io/states/[0-9]+/get/fault_str$",
        "^openWB/io/states/[0-9]+/set/analog_input$",
        "^openWB/io/states/[0-9]+/set/analog_output$",
        "^openWB/io/states/[0-9]+/set/digital_input$",
        "^openWB/io/states/[0-9]+/set/digital_output$",

        "^openWB/mqtt/bat/[0-9]+/get/power$",
        "^openWB/mqtt/bat/[0-9]+/get/soc$",
        "^openWB/mqtt/bat/[0-9]+/get/imported$",
        "^openWB/mqtt/bat/[0-9]+/get/exported$",
        "^openWB/mqtt/bat/[0-9]+/set/power_limit$",
        "^openWB/mqtt/chargepoint/[0-9]+/set/current$",
        "^openWB/mqtt/chargepoint/[0-9]+/set/phases_to_use$",
        "^openWB/mqtt/chargepoint/[0-9]+/get/currents$",
        "^openWB/mqtt/chargepoint/[0-9]+/get/power$",
        "^openWB/mqtt/chargepoint/[0-9]+/get/plug_state$",
        "^openWB/mqtt/chargepoint/[0-9]+/get/charge_state$",
        "^openWB/mqtt/chargepoint/[0-9]+/get/phases_in_use$",
        "^openWB/mqtt/chargepoint/[0-9]+/get/imported$",
        "^openWB/mqtt/chargepoint/[0-9]+/get/exported$",
        "^openWB/mqtt/chargepoint/[0-9]+/get/voltages$",
        "^openWB/mqtt/chargepoint/[0-9]+/get/power_factors$",
        "^openWB/mqtt/chargepoint/[0-9]+/get/rfid$",
        "^openWB/mqtt/chargepoint/[0-9]+/get/rfid_timestamp$",
        "^openWB/mqtt/consumer/[0-9]+/get/currents$",
        "^openWB/mqtt/consumer/[0-9]+/get/rfid$",
        "^openWB/mqtt/consumer/[0-9]+/get/rfid_timestamp$",
        "^openWB/mqtt/consumer/[0-9]+/get/imported$",
        "^openWB/mqtt/consumer/[0-9]+/get/exported$",
        "^openWB/mqtt/consumer/[0-9]+/get/power$",
        "^openWB/mqtt/consumer/[0-9]+/get/powers$",
        "^openWB/mqtt/consumer/[0-9]+/get/voltages$",
        "^openWB/mqtt/consumer/[0-9]+/set/power$",
        "^openWB/mqtt/consumer/[0-9]+/set/switch$",
        "^openWB/mqtt/counter/[0-9]+/get/currents$",
        "^openWB/mqtt/counter/[0-9]+/get/imported$",
        "^openWB/mqtt/counter/[0-9]+/get/exported$",
        "^openWB/mqtt/counter/[0-9]+/get/power$",
        "^openWB/mqtt/counter/[0-9]+/get/frequency$",
        "^openWB/mqtt/counter/[0-9]+/get/power_factors$",
        "^openWB/mqtt/counter/[0-9]+/get/powers$",
        "^openWB/mqtt/counter/[0-9]+/get/voltages$",
        "^openWB/mqtt/inverter/[0-9]+/get/currents$",
        "^openWB/mqtt/inverter/[0-9]+/get/power$",
        "^openWB/mqtt/inverter/[0-9]+/get/exported$",
        "^openWB/mqtt/inverter/[0-9]+/get/dc_power$",
        "^openWB/mqtt/vehicle/[0-9]+/get/odometer$",
        "^openWB/mqtt/vehicle/[0-9]+/get/range$",
        "^openWB/mqtt/vehicle/[0-9]+/get/soc$",
        "^openWB/mqtt/vehicle/[0-9]+/get/soc_timestamp$",

        "^openWB/set/log/request",
        "^openWB/set/log/data",

        "^openWB/optional/ep/configured$",
        "^openWB/optional/ep/controllable$",
        "^openWB/optional/ep/get/prices$",
        "^openWB/optional/ep/flexible_tariff/get/fault_state$",
        "^openWB/optional/ep/flexible_tariff/get/fault_str$",
        "^openWB/optional/ep/flexible_tariff/get/prices$",
        "^openWB/optional/ep/flexible_tariff/get/force_update$",
        "^openWB/optional/ep/flexible_tariff/get/last_update_time$",
        "^openWB/optional/ep/flexible_tariff/get/next_query_time$",
        "^openWB/optional/ep/flexible_tariff/provider$",
        "^openWB/optional/ep/grid_fee/get/fault_state$",
        "^openWB/optional/ep/grid_fee/get/fault_str$",
        "^openWB/optional/ep/grid_fee/get/prices$",
        "^openWB/optional/ep/grid_fee/get/force_update$",
        "^openWB/optional/ep/grid_fee/get/last_update_time$",
        "^openWB/optional/ep/grid_fee/get/next_query_time$",
        "^openWB/optional/ep/grid_fee/provider$",
        "^openWB/optional/ep/pv_price/get/fault_state$",
        "^openWB/optional/ep/pv_price/get/fault_str$",
        "^openWB/optional/ep/pv_price/get/next_query_time$",
        "^openWB/optional/ep/pv_price/get/prices$",
        "^openWB/optional/ep/pv_price/get/force_update$",
        "^openWB/optional/ep/pv_price/get/last_update_time$",
        "^openWB/optional/ep/pv_price/provider$",
        "^openWB/optional/ep/bat_price/get/fault_state$",
        "^openWB/optional/ep/bat_price/get/fault_str$",
        "^openWB/optional/ep/bat_price/get/next_query_time$",
        "^openWB/optional/ep/bat_price/get/prices$",
        "^openWB/optional/ep/bat_price/get/force_update$",
        "^openWB/optional/ep/bat_price/get/last_update_time$",
        "^openWB/optional/ep/bat_price/provider$",
        "^openWB/optional/ep/feed_in_price/get/fault_state$",
        "^openWB/optional/ep/feed_in_price/get/fault_str$",
        "^openWB/optional/ep/feed_in_price/get/force_update$",
        "^openWB/optional/ep/feed_in_price/get/last_update_time$",
        "^openWB/optional/ep/feed_in_price/get/next_query_time$",
        "^openWB/optional/ep/feed_in_price/get/prices$",
        "^openWB/optional/ep/feed_in_price/provider$",
        "^openWB/optional/ep/cp_price/get/fault_state$",
        "^openWB/optional/ep/cp_price/get/fault_str$",
        "^openWB/optional/ep/cp_price/get/force_update$",
        "^openWB/optional/ep/cp_price/get/last_update_time$",
        "^openWB/optional/ep/cp_price/get/next_query_time$",
        "^openWB/optional/ep/cp_price/get/prices$",
        "^openWB/optional/ep/cp_price/provider$",
        "^openWB/optional/forecast/configured$",
        "^openWB/optional/forecast/provider$",
        "^openWB/optional/forecast/get/fault_state$",
        "^openWB/optional/forecast/get/fault_str$",
        "^openWB/optional/forecast/get/force_update$",
        "^openWB/optional/forecast/get/values$",
        "^openWB/optional/forecast/get/today_values$",
        "^openWB/optional/forecast/get/tomorrow_values$",
        "^openWB/optional/forecast/get/daily_kwh$",
        "^openWB/optional/forecast/get/today_kwh$",
        "^openWB/optional/forecast/get/tomorrow_kwh$",
        "^openWB/optional/forecast/get/next_query_time$",
        "^openWB/optional/forecast/get/last_update_time$",
        "^openWB/optional/int_display/active$",
        "^openWB/optional/int_display/detected$",
        "^openWB/optional/int_display/on_if_plugged_in$",
        "^openWB/optional/int_display/pin_active$",
        "^openWB/optional/int_display/pin_code$",
        "^openWB/optional/int_display/standby$",
        "^openWB/optional/int_display/rotation$",
        "^openWB/optional/int_display/theme$",
        "^openWB/optional/int_display/only_local_charge_points$",
        "^openWB/optional/monitoring/config$",
        "^openWB/optional/rfid/active$",
        "^openWB/optional/rfid/tags/.+$",
        "^openWB/optional/ocpp/config$",

        "^openWB/pv/config/configured$",
        "^openWB/pv/get/exported$",
        "^openWB/pv/get/fault_state$",
        "^openWB/pv/get/fault_str$",
        "^openWB/pv/get/power$",
        "^openWB/pv/get/daily_exported$",
        "^openWB/pv/get/monthly_exported$",
        "^openWB/pv/get/yearly_exported$",
        "^openWB/pv/[0-9]+/config/max_ac_out$",
        "^openWB/pv/[0-9]+/get/exported$",
        "^openWB/pv/[0-9]+/get/power$",
        "^openWB/pv/[0-9]+/get/currents$",
        "^openWB/pv/[0-9]+/get/energy$",
        "^openWB/pv/[0-9]+/get/daily_exported$",
        "^openWB/pv/[0-9]+/get/monthly_exported$",
        "^openWB/pv/[0-9]+/get/yearly_exported$",
        "^openWB/pv/[0-9]+/get/fault_state$",
        "^openWB/pv/[0-9]+/get/fault_str$",

        "^openWB/vehicle/set/vehicle_update_completed$",
        "^openWB/vehicle/template/ev_template/[0-9]+$",
        "^openWB/vehicle/template/charge_template/[0-9]+/time_charging/plans/[0-9]+$",  # OBSOLET seit 2.1.8
        # OBSOLET seit 2.1.8
        "^openWB/vehicle/template/charge_template/[0-9]+/chargemode/scheduled_charging/plans/[0-9]+$",
        "^openWB/vehicle/template/charge_template/[0-9]+",
        "^openWB/vehicle/[0-9]+/charge_template$",
        "^openWB/vehicle/[0-9]+/ev_template$",
        "^openWB/vehicle/[0-9]+/name$",
        "^openWB/vehicle/[0-9]+/color$",
        "^openWB/vehicle/[0-9]+/info$",
        "^openWB/vehicle/[0-9]+/soc_module/calculated_soc_state$",
        "^openWB/vehicle/[0-9]+/soc_module/config$",
        "^openWB/vehicle/[0-9]+/soc_module/general_config$",
        "^openWB/vehicle/[0-9]+/tag_id$",
        "^openWB/vehicle/[0-9]+/charge_without_ocpp$",
        "^openWB/vehicle/[0-9]+/get/fault_state$",
        "^openWB/vehicle/[0-9]+/get/fault_str$",
        "^openWB/vehicle/[0-9]+/get/force_soc_update$",
        "^openWB/vehicle/[0-9]+/get/odometer$",
        "^openWB/vehicle/[0-9]+/get/range$",
        "^openWB/vehicle/[0-9]+/get/soc$",
        "^openWB/vehicle/[0-9]+/get/soc_request_timestamp$",
        "^openWB/vehicle/[0-9]+/get/soc_timestamp$",
        "^openWB/vehicle/[0-9]+/match_ev/selected$",
        "^openWB/vehicle/[0-9]+/match_ev/tag_id$",
        "^openWB/vehicle/[0-9]+/set/soc_error_counter$",

        "^openWB/LegacySmartHome/config/get/logLevel$",
        "^openWB/LegacySmartHome/config/get/maxBatteryPower$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_actor$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_acthortype$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_acthorpower$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_ausschaltschwelle$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_ausschalturl$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_ausschaltverzoegerung$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_configured$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_canSwitch$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_einschalturl$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_chan$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_dacport$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_deactivateper$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_deactivateWhileEvCharging$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_differentMeasurement$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_einschaltschwelle$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_einschaltverzoegerung$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_endTime$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_finishTime$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_homeConsumtion$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_idmnav$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_idmueb$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_ip$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_lambdaueb$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_leistungurl$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_manual_control$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_manwatt$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_maxeinschaltdauer$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_maxueb$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_mindayeinschaltdauer$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_mineinschaltdauer$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_measchan$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_measureavmusername$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_measureavmpassword$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_measureavmactor$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_measureid$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_measureip$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_measuresmaage$"
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_measuresmaser$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_measurePortSdm$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_measureshauth$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_measureshusername$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_measureshpassword$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_measureType$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_measureurl$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_measureurlc$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_measurejsonurl$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_measurejsonpower$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_measurejsoncounter$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_name$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_nxdacxxtype$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_nxdacxxueb$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_nonewatt$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_offTime$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_onTime$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_onuntilTime$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_password$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_pbip$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_pbtype$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_setauto$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_shusername$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_shpassword$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_shauth$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_startTime$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_startupDetection$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_standbyPower$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_standbyDuration$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_startupMulDetection$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_stateurl$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_speichersocbeforestart$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_speichersocbeforestop$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_temperatur_configured$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_type$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_updatesec$",
        "^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_username$",
        "^openWB/LegacySmartHome/config/set/Devices/[0-9]+/mode$",
        "^openWB/LegacySmartHome/Devices/[0-9]+/device_manual_control$",
        "^openWB/LegacySmartHome/Devices/[0-9]+/mode$",
        "^openWB/LegacySmartHome/Devices/[0-9]+/WHImported_temp$",
        "^openWB/LegacySmartHome/Devices/[0-9]+/RunningTimeToday$",
        "^openWB/LegacySmartHome/Devices/[0-9]+/oncountnor$",
        "^openWB/LegacySmartHome/Devices/[0-9]+/OnCntStandby$",
        "^openWB/LegacySmartHome/Devices/[1-2]+/TemperatureSensor[0-2]$",
        "^openWB/LegacySmartHome/Status/maxspeicherladung$",
        "^openWB/LegacySmartHome/Status/wattnichtschalt$",
        "^openWB/LegacySmartHome/Status/wattnichtHaus$",
        "^openWB/LegacySmartHome/Status/uberschuss$",
        "^openWB/LegacySmartHome/Status/uberschussoffset$",

        "^openWB/system/available_branches",
        "^openWB/system/backup_cloud/config$",
        "^openWB/system/boot_done$",
        "^openWB/system/configurable/backup_clouds$",
        "^openWB/system/backup_cloud/backup_before_update$",
        "^openWB/system/backup_password$",
        "^openWB/system/configurable/chargepoints$",
        "^openWB/system/configurable/chargepoints_internal$",
        "^openWB/system/configurable/consumers$",
        "^openWB/system/configurable/devices_components$",
        "^openWB/system/configurable/flexible_tariffs$",
        "^openWB/system/configurable/forecasts$",
        "^openWB/system/configurable/grid_fees$",
        "^openWB/system/configurable/display_themes$",
        "^openWB/system/configurable/io_actions$",
        "^openWB/system/configurable/io_devices$",
        "^openWB/system/configurable/monitoring$",
        "^openWB/system/configurable/soc_modules$",
        "^openWB/system/configurable/web_themes$",
        "^openWB/system/current_branch",
        "^openWB/system/current_branch_commit",
        "^openWB/system/current_commit",
        "^openWB/system/current_commit_hash$",
        "^openWB/system/current_missing_commits",
        "^openWB/system/dataprotection_acknowledged$",
        "^openWB/system/update_feedback$",
        "^openWB/system/installAssistantDone$",
        "^openWB/system/datastore_version",
        "^openWB/system/debug_level$",
        "^openWB/system/device/[0-9]+/component/[0-9]+/config$",
        "^openWB/system/device/[0-9]+/component/[0-9]+/simulation$",
        "^openWB/system/device/[0-9]+/component/[0-9]+/simulation/power_present$",
        "^openWB/system/device/[0-9]+/component/[0-9]+/simulation/present_exported$",
        "^openWB/system/device/[0-9]+/component/[0-9]+/simulation/present_imported$",
        "^openWB/system/device/[0-9]+/component/[0-9]+/simulation/timestamp_present$",
        "^openWB/system/device/[0-9]+/config$",
        "^openWB/system/device/module_update_completed$",
        "^openWB/system/file_operation_version$",
        "^openWB/system/hostname$",
        "^openWB/system/io/[0-9]+/config$",
        "^openWB/system/ip_address$",
        "^openWB/system/lastlivevaluesJson$",
        "^openWB/system/log_data_ready$",
        "^openWB/system/mac_address$",
        "^openWB/system/mqtt/bridge/[0-9]+$",
        "^openWB/system/mqtt/valid_partner_ids$",
        "^openWB/system/os_version$",
        "^openWB/system/pnp_ip$",
        "^openWB/system/python_runtime_version$",
        "^openWB/system/release_train$",
        "^openWB/system/secondary_auto_update$",
        "^openWB/system/security/user_management_active$",
        "^openWB/system/security/access_allowed$",
        "^openWB/system/security/access/Settings$",
        "^openWB/system/security/access/Status$",
        "^openWB/system/security/access/ChargeLog$",
        "^openWB/system/security/access/Chart$",
        "^openWB/system/security/access/GeneralConfiguration$",
        "^openWB/system/security/access/DisplayConfiguration$",
        "^openWB/system/security/access/IdentificationConfiguration$",
        "^openWB/system/security/access/GeneralChargeConfiguration$",
        "^openWB/system/security/access/SurplusChargeConfiguration$",
        "^openWB/system/security/access/ActiveBatControlConfiguration$",
        "^openWB/system/security/access/HardwareInstallation$",
        "^openWB/system/security/access/LoadManagementConfiguration$",
        "^openWB/system/security/access/ForecastConfiguration$",
        "^openWB/system/security/access/ElectricityPricesConfiguration$",
        "^openWB/system/security/access/ChargePointInstallation$",
        "^openWB/system/security/access/VehicleConfiguration$",
        "^openWB/system/security/access/ConsumerConfiguration$",
        "^openWB/system/security/access/IoConfiguration$",
        "^openWB/system/security/access/LegacySmartHomeConfiguration$",
        "^openWB/system/security/access/InstallAssistant$",
        "^openWB/system/security/access/TenantEnergyConfiguration$",
        "^openWB/system/security/access/CloudConfiguration$",
        "^openWB/system/security/access/MqttBridgeConfiguration$",
        "^openWB/system/security/access/DebugConfiguration$",
        "^openWB/system/security/access/Support$",
        "^openWB/system/security/access/DataManagement$",
        "^openWB/system/security/access/SecurityConfiguration$",
        "^openWB/system/security/access/SystemConfiguration$",
        "^openWB/system/security/access/LegalSettings$",
        "^openWB/system/time$",
        "^openWB/system/update_in_progress$",
        "^openWB/system/usage_terms_acknowledged$",
        "^openWB/system/version$",
    ]

    default_topics_with_wildcards = (
        ("openWB/chargepoint/{}/get/ocpp/backend_message", None),
        ("openWB/chargepoint/{}/get/ocpp/remote_start", False),
        ("openWB/chargepoint/{}/get/ocpp/authorization_flow_status", None),
        ("openWB/chargepoint/{}/get/ocpp/availability", [True, True]),
        ("openWB/chargepoint/{}/get/ocpp/connected", False),
        ("openWB/chargepoint/{}/get/ocpp/config", get_ocpp_config_default()),
        ("openWB/chargepoint/{}/get/ocpp/last_connection_settings", None),
        ("openWB/chargepoint/{}/get/ocpp/pending_availability", [False, False]),
        ("openWB/chargepoint/{}/get/ocpp/pending_transactions", []),
        ("openWB/chargepoint/{}/get/ocpp/previous_chargebox_id", None),
        ("openWB/chargepoint/{}/get/ocpp/remote_stop", False),
        ("openWB/chargepoint/{}/get/ocpp/reset", False),
        ("openWB/chargepoint/{}/get/ocpp/rfid_stop", False),
        ("openWB/chargepoint/{}/get/ocpp/tag_accepted", False),
        ("openWB/chargepoint/{}/get/ocpp/transaction_id", None),
        ("openWB/chargepoint/{}/get/ocpp/transaction_id_tag", None),
        ("openWB/chargepoint/{}/get/ocpp/unlock_stop", False),
        ("openWB/vehicle/{}/charge_without_ocpp", False),
    )

    default_topic = (
        ("openWB/bat/config/bat_control_activated", False),
        ("openWB/bat/config/power_limit_mode", "mode_no_discharge"),
        ("openWB/bat/config/power_limit_condition", "vehicle_charging"),
        ("openWB/bat/config/bat_control_min_soc", 5),
        ("openWB/bat/config/bat_control_max_soc", 90),
        ("openWB/bat/config/manual_mode", "manual_disable"),
        ("openWB/bat/config/price_limit_activated", False),
        ("openWB/bat/config/price_limit", 0.3),
        ("openWB/bat/config/price_charge_activated", False),
        ("openWB/bat/config/charge_limit", 0.3),
        ("openWB/bat/config/configured", False),
        ("openWB/bat/get/fault_state", 0),
        ("openWB/bat/get/fault_str", NO_ERROR),
        ("openWB/bat/get/power_limit_controllable", False),
        ("openWB/chargepoint/get/power", 0),
        ("openWB/chargepoint/template/0", get_chargepoint_template_default()),
        ("openWB/counter/get/hierarchy", []),
        ("openWB/counter/get/loadmanagement_prios", [{"type": "vehicle", "id": 0}]),
        ("openWB/counter/config/consider_less_charging", counter_all_data.Config().consider_less_charging),
        ("openWB/vehicle/0/name", "Standard-Fahrzeug"),
        ("openWB/vehicle/0/color", DEFAULT_COLORS.VEHICLE.value),
        ("openWB/vehicle/0/info", {"manufacturer": None, "model": None}),
        ("openWB/vehicle/0/charge_template", ev.Ev(0).charge_template.data.id),
        ("openWB/vehicle/0/soc_module/config", NO_MODULE),
        ("openWB/vehicle/0/soc_module/general_config", asdict(GeneralVehicleConfig())),
        ("openWB/vehicle/0/ev_template", ev.Ev(0).ev_template.data.id),
        ("openWB/vehicle/0/tag_id", ev.Ev(0).data.tag_id),
        ("openWB/vehicle/0/charge_without_ocpp", False),
        ("openWB/vehicle/0/get/soc", ev.Ev(0).data.get.soc),
        ("openWB/vehicle/template/ev_template/0", asdict(EvTemplateData(name="Standard-Fahrzeug-Profil",
                                                                        min_current=10))),
        ("openWB/vehicle/template/charge_template/0", get_charge_template_default()),
        ("openWB/general/allow_unencrypted_access", True),
        ("openWB/general/charge_log_data_config", get_default_charge_log_columns()),
        ("openWB/general/chargemode_config/bat/mode", BatConsiderationMode.EV_MODE.value),
        ("openWB/general/chargemode_config/bat/power_discharge", 1000),
        ("openWB/general/chargemode_config/bat/power_discharge_active", True),
        ("openWB/general/chargemode_config/bat/min_soc", 50),
        ("openWB/general/chargemode_config/bat/max_soc", 70),
        ("openWB/general/chargemode_config/bat/power_reserve", 200),
        ("openWB/general/chargemode_config/bat/power_reserve_active", True),
        ("openWB/general/chargemode_config/surplus/control_range", [0, 230]),
        ("openWB/general/chargemode_config/surplus/feed_in_limit", False),
        ("openWB/general/chargemode_config/surplus/vehicle/switch_off_threshold", 0),
        ("openWB/general/chargemode_config/surplus/vehicle/switch_off_delay", 60),
        ("openWB/general/chargemode_config/surplus/vehicle/switch_on_delay", 30),
        ("openWB/general/chargemode_config/surplus/vehicle/switch_on_threshold", 1500),
        ("openWB/general/chargemode_config/surplus/feed_in_yield", 0),
        ("openWB/general/chargemode_config/surplus/vehicle/phase_switch_delay", 7),
        ("openWB/general/chargemode_config/surplus/vehicle/retry_failed_phase_switches",
         ChargemodeConfigSurplusVehicle().retry_failed_phase_switches),
        ("openWB/general/chargemode_config/surplus/consumer/switch_on_delay", 60),
        ("openWB/general/chargemode_config/surplus/consumer/switch_off_delay", 60),
        ("openWB/general/chargemode_config/surplus/consumer/switch_off_threshold", 0),
        ("openWB/general/chargemode_config/unbalanced_load", False),
        ("openWB/general/chargemode_config/unbalanced_load_limit", 18),
        ("openWB/general/control_interval", 10),
        ("openWB/general/extern", False),
        ("openWB/general/extern_display_mode", "primary"),
        ("openWB/general/grid_protection_configured", True),
        ("openWB/general/http_api", False),
        ("openWB/general/legacy_smarthome_active", True),
        ("openWB/general/modbus_control", False),
        ("openWB/general/prices/cost_mode", Prices().cost_mode),
        ("openWB/general/prices/fixed_price", Prices().fixed_price),
        ("openWB/general/range_unit", "km"),
        ("openWB/general/temporary_charge_templates_active", False),
        ("openWB/general/web_theme", asdict(KoalaWebTheme())),
        ("openWB/graph/config/duration", 120),
        ("openWB/internal_chargepoint/0/data/parent_cp", None),
        ("openWB/internal_chargepoint/1/data/parent_cp", None),
        ("openWB/optional/ep/flexible_tariff/provider", NO_MODULE),
        ("openWB/optional/ep/grid_fee/provider", NO_MODULE),
        ("openWB/optional/ep/pv_price/provider",
         asdict(FixedHoursPvPrice(configuration=FixedHoursTariffConfiguration(default_price=0.00015)))),
        ("openWB/optional/ep/bat_price/provider",
         asdict(FixedHoursBatPrice(configuration=FixedHoursTariffConfiguration(default_price=0.0002)))),
        ("openWB/optional/ep/feed_in_price/provider",
         asdict(FixedHoursFeedInPrice(configuration=FixedHoursTariffConfiguration(default_price=0.00008)))),
        ("openWB/optional/ep/cp_price/provider",
         asdict(FixedHoursCpPrice(configuration=FixedHoursTariffConfiguration(default_price=0.0)))),
        ("openWB/optional/forecast/configured", False),
        ("openWB/optional/forecast/provider", NO_MODULE),
        ("openWB/optional/int_display/active", True),
        ("openWB/optional/int_display/detected", True),
        ("openWB/optional/int_display/on_if_plugged_in", True),
        ("openWB/optional/int_display/pin_active", False),
        ("openWB/optional/int_display/pin_code", "0000"),
        ("openWB/optional/int_display/standby", 60),
        ("openWB/optional/int_display/rotation", 0),
        ("openWB/optional/int_display/theme", asdict(NativeDisplayTheme())),
        ("openWB/optional/int_display/only_local_charge_points", False),
        ("openWB/optional/monitoring/config", NO_MODULE),
        ("openWB/optional/ocpp/config", asdict(OcppConfig())),
        ("openWB/optional/rfid/active", False),
        ("openWB/pv/config/configured", False),
        ("openWB/system/backup_password", None),
        ("openWB/system/backup_cloud/config", NO_MODULE),
        ("openWB/system/backup_cloud/backup_before_update", True),
        ("openWB/system/current_branch", None),
        ("openWB/system/current_commit", None),
        ("openWB/system/installAssistantDone", False),
        ("openWB/system/dataprotection_acknowledged", False),
        # None requests the initial choice; an existing acceptance or rejection is preserved.
        ("openWB/system/update_feedback", None),
        ("openWB/system/datastore_version", list(range(DATASTORE_VERSION))),
        ("openWB/system/usage_terms_acknowledged", False),
        ("openWB/system/debug_level", 30),
        ("openWB/system/device/module_update_completed", True),
        ("openWB/system/hostname", "unknown"),
        ("openWB/system/ip_address", "unknown"),
        ("openWB/system/mqtt/valid_partner_ids", []),
        ("openWB/system/mac_address", "unknown"),
        ("openWB/system/pnp_ip", {"address": "192.168.193.250", "prefix": 24}),
        ("openWB/system/python_runtime_version", f"{sys.version.split()[0]}"),
        ("openWB/system/release_train", "master"),
        ("openWB/system/secondary_auto_update", True),
        ("openWB/system/serial_number", get_serial_number()),
        ("openWB/system/security/user_management_active", False),
        # the following topics in openWB/system/security/ must default to True!
        # ACLs will restrict access to this topics if user management is active so that the UI can distinguish
        # between "no access" (no topic received) and "access" (topic received)
        ("openWB/system/security/access_allowed", True),
        ("openWB/system/security/access/Settings", True),
        ("openWB/system/security/access/Status", True),
        ("openWB/system/security/access/ChargeLog", True),
        ("openWB/system/security/access/Chart", True),
        ("openWB/system/security/access/GeneralConfiguration", True),
        ("openWB/system/security/access/DisplayConfiguration", True),
        ("openWB/system/security/access/IdentificationConfiguration", True),
        ("openWB/system/security/access/GeneralChargeConfiguration", True),
        ("openWB/system/security/access/SurplusChargeConfiguration", True),
        ("openWB/system/security/access/ActiveBatControlConfiguration", True),
        ("openWB/system/security/access/HardwareInstallation", True),
        ("openWB/system/security/access/LoadManagementConfiguration", True),
        ("openWB/system/security/access/ForecastConfiguration", True),
        ("openWB/system/security/access/ElectricityPricesConfiguration", True),
        ("openWB/system/security/access/ChargePointInstallation", True),
        ("openWB/system/security/access/VehicleConfiguration", True),
        ("openWB/system/security/access/ConsumerConfiguration", True),
        ("openWB/system/security/access/IoConfiguration", True),
        ("openWB/system/security/access/LegacySmartHomeConfiguration", True),
        ("openWB/system/security/access/InstallAssistant", True),
        ("openWB/system/security/access/TenantEnergyConfiguration", True),
        ("openWB/system/security/access/CloudConfiguration", True),
        ("openWB/system/security/access/MqttBridgeConfiguration", True),
        ("openWB/system/security/access/DebugConfiguration", True),
        ("openWB/system/security/access/Support", True),
        ("openWB/system/security/access/DataManagement", True),
        ("openWB/system/security/access/SecurityConfiguration", True),
        ("openWB/system/security/access/SystemConfiguration", True),
        ("openWB/system/security/access/LegalSettings", True),
    )
    invalid_topic = (
        # Tuple: (Regex, callable)
        # "callable" must resolve to True if topic has to be deleted
        # "callable" parameters:
        # topic: current topic to validate
        # payload: current payload to validate if needed
        # received_topics: dict of all received topics if needed
        (
            "/chargepoint/[0-9]+/",
            lambda topic, payload, received_topics:
            f"openWB/chargepoint/{get_index(topic)}/config" not in received_topics.keys()
        ),
        ("/int_display/theme$", lambda topic, payload, received_topics: isinstance(decode_payload(payload), str))
    )

    def __init__(self) -> None:
        self.all_received_topics = {}
        self.base_path = Path(__file__).resolve().parents[2]

    def update(self):
        log.debug("Broker-Konfiguration aktualisieren")
        BrokerClient("update-config", self.on_connect, self.on_message).start_finite_loop()
        try:
            # erst breaking changes auflösen, sonst sind alte Topics schon gelöscht
            self.__solve_breaking_changes()
            self.__remove_outdated_topics()
            self._remove_invalid_topics()
            self.__pub_missing_defaults()
            self.__update_version()
            self.__start_filesystem_migrations()
        except Exception:
            log.exception("Fehler bei der Aktualisierung des Brokers.")
            pub_system_message({}, "Fehler bei der Aktualisierung der Konfiguration des Brokers.", MessageType.ERROR)
        finally:
            self.__update_topic("openWB/system/update_config_completed", True)

    def on_connect(self,
                   client: MqttClient,
                   userdata: Any,
                   flags: ConnectFlags,
                   reason_code: ReasonCode,
                   properties: Optional[Properties]) -> None:
        """ connect to broker and subscribe to set topics
        """
        client.subscribe("openWB/#", 2)

    def on_message(self, client: MqttClient, userdata, msg: MQTTMessage):
        self.all_received_topics.update({msg.topic: msg.payload})

    def __update_topic(self, topic: str, payload):
        """ publish topic to broker and update all_received_topics
        set- and sub-data are not yet initialized, so we have to publish directly into the topic without adding "set/"
        """
        Pub().pub(topic, payload)
        if payload == "":
            del self.all_received_topics[topic]
        else:
            self.all_received_topics[topic] = copy.deepcopy(payload)

    def __remove_outdated_topics(self):
        """ remove outdated topics from all_received_topics and broker
        take care with dynamic branches! e.g. vehicle/x/...
        """
        # deleting list items while in iteration throws runtime error, so we collect all topics to delete
        removed_topics = []
        for topic in self.all_received_topics.keys():
            for valid_topic in self.valid_topic:
                if re.search(valid_topic, topic) is not None:
                    break
            else:
                log.debug(f"Ungültiges Topic zum Startzeitpunkt: {topic}")
                removed_topics += [topic]
        # delete topics to allow setting new defaults afterwards
        for topic in removed_topics:
            self.__update_topic(topic, "")

    def _remove_invalid_topics(self):
        """ remove invalid topics from all_received_topics and broker
        """
        # deleting list items while in iteration throws runtime error, so we collect all topics to delete
        topics_to_delete = []
        for topic, payload in self.all_received_topics.items():
            for invalid_topic_regex, invalid_topic_check in self.invalid_topic:
                if (re.search(invalid_topic_regex, topic) is not None and
                        invalid_topic_check(topic, payload, self.all_received_topics)):
                    log.debug(f"Ungültiges Topic '{topic}': {str(payload)}")
                    topics_to_delete.append(topic)
        # delete topics to allow setting new defaults afterwards
        for topic in topics_to_delete:
            self.__update_topic(topic, "")

    def __default_topic_with_wildcards(self):
        """Expand default topic patterns for all discovered numeric IDs.
        """
        expanded_defaults = []
        for topic_template, default_payload in self.default_topics_with_wildcards:
            prefix, wildcard, suffix = topic_template.partition("{}")
            if not wildcard:
                continue
            id_pattern = re.compile(rf"^{re.escape(prefix)}([0-9]+)(?:/|$)")
            topic_ids = {
                match.group(1)
                for topic in self.all_received_topics
                if (match := id_pattern.match(topic)) is not None
            }
            for topic_id in topic_ids:
                topic = f"{prefix}{topic_id}{suffix}"
                expanded_defaults.append((topic, default_payload))
        return expanded_defaults

    def __pub_missing_defaults(self):
        """ publish missing required default topics to broker and update all_received_topics
        """
        missing_topics = {}
        default_topics = (*self.default_topic, *self.__default_topic_with_wildcards())
        for topic, default_payload in default_topics:
            if topic not in self.all_received_topics.keys():
                log.debug(f"Setze Topic '{topic}' auf Standardwert '{str(default_payload)}'")
                missing_topics[topic] = default_payload
        for topic, payload in missing_topics.items():
            self.__update_topic(topic, payload)

    def __update_version(self):
        """ update openWB/system/version topic with current version from filesystem
        """
        with open(self.base_path / "web" / "version", "r") as f:
            version = f.read().splitlines()[0]
        self.__update_topic("openWB/system/version", version)

    def __solve_breaking_changes(self) -> None:
        """ datastore_version ist eine Liste mit allen durchgeführten datastore-Upgrades, damit bei Patch-Versionen
        einzelne Upgrades übersprungen werden können und bei einem anschließenden Major-Upgrade alle fehlenden Upgrades
        durchgeführt werden."""
        datastore_versions = decode_payload(self.all_received_topics.get("openWB/system/datastore_version"))
        if datastore_versions is None or isinstance(datastore_versions, int):
            datastore_versions = list(range(datastore_versions or self.DATASTORE_VERSION+1))
            self.__update_topic("openWB/system/datastore_version", datastore_versions)
        log.debug(f"current datastore version: {datastore_versions}")
        log.debug(f"target datastore version: {self.DATASTORE_VERSION}")
        for version in list(range(self.DATASTORE_VERSION+1)):
            try:
                if version not in datastore_versions:
                    log.debug(f"upgrading datastore version '{version}'")
                    getattr(self, f"upgrade_datastore_{version}")()
            except AttributeError:
                log.error(f"missing upgrade function! '{version}'")
            except Exception:
                log.exception("Fehler bei der Aktualisierung des Brokers.")
                pub_system_message(
                    {}, "Fehler bei der Aktualisierung der Konfiguration des Brokers.", MessageType.ERROR)

    def __start_filesystem_migrations(self) -> None:
        """
        Startet in einem eigen Prozess die Filesystem_Migration
        -> alle folgenden upgrade_file_operation_X werden nacheinander und nicht parallel abgearbeitet
        """
        process = subprocess.Popen(
            [sys.executable, "-m", "helpermodules.filesystem_migrations"],
            cwd=self.base_path / "packages",
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
        log.debug("Dateisystem-Migrationen gestartet, PID: %s", process.pid)

    def _loop_all_received_topics(self, callback) -> None:
        modified_topics = {}
        for topic, payload in self.all_received_topics.items():
            try:
                updated_topics = callback(topic, payload)
                if updated_topics is not None:
                    modified_topics.update(updated_topics)
            except Exception:
                log.exception(f"Fehler beim Aktualisieren von '{topic}' mit Payload '{payload}'")
        for topic, payload in modified_topics.items():
            self.__update_topic(topic, payload)

    def _append_datastore_version(self, version: int) -> None:
        datastore_versions = decode_payload(self.all_received_topics.get("openWB/system/datastore_version"))
        if version not in datastore_versions:
            datastore_versions.append(version)
            self.__update_topic("openWB/system/datastore_version", datastore_versions)

    def upgrade_datastore_0(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            modified_topics = {}
            # prevent_switch_stop auf zwei Einstellungen prevent_phase_switch und prevent_charge_stop aufteilen
            if "openWB/vehicle/template/ev_template/" in topic:
                payload = decode_payload(payload)
                if "prevent_switch_stop" in payload:
                    combined_setting = payload["prevent_switch_stop"]
                    payload.pop("prevent_switch_stop")
                    payload.update({"prevent_charge_stop": combined_setting, "prevent_phase_switch": combined_setting})
                    modified_topics[topic] = payload
            # Alpha2
            # zu konfiguriertem Wechselrichter die maximale Ausgangsleistung hinzufügen
            regex = re.search("(openWB/pv/[0-9]+)/get/fault_state", topic)
            if regex is not None:
                module = regex.group(1)
                if f"{module}/config/max_ac_out" not in self.all_received_topics.keys():
                    modified_topics[f"{module}/config/max_ac_out"] = 0

            # prevent_switch_stop auf zwei Einstellungen prevent_phase_switch und prevent_charge_stop aufteilen
            if re.search("^openWB/system/device/[0-9]+/config$", topic) is not None:
                payload = decode_payload(payload)
                if payload["type"] == "http":
                    index = get_index(topic)
                    for topic, payload in self.all_received_topics.items():
                        if re.search(f"^openWB/system/device/{index}/component/[0-9]+/config$", topic) is not None:
                            payload = decode_payload(payload)
                            if payload["type"] == "inverter" and "counter_path" in payload["configuration"]:
                                updated_payload = payload
                                updated_payload["configuration"]["exported_path"] = payload[
                                    "configuration"]["counter_path"]
                                updated_payload["configuration"].pop("counter_path")
                                modified_topics[topic] = updated_payload
                elif payload["type"] == "json":
                    index = get_index(topic)
                    for topic, payload in self.all_received_topics.items():
                        if re.search(f"^openWB/system/device/{index}/component/[0-9]+/config$", topic) is not None:
                            payload = decode_payload(payload)
                            if payload["type"] == "inverter" and "jq_counter" in payload["configuration"]:
                                updated_payload = payload
                                updated_payload["configuration"]["jq_exported"] = payload["configuration"]["jq_counter"]
                                updated_payload["configuration"].pop("jq_counter")
                                modified_topics[topic] = updated_payload
                elif payload["type"] == "byd":
                    updated_payload = payload
                    updated_payload["configuration"]["user"] = payload["configuration"]["username"]
                    updated_payload["configuration"].pop("username")
                    modified_topics[topic] = updated_payload
                elif payload["type"] == "good_we":
                    updated_payload = payload
                    updated_payload["configuration"]["modbus_id"] = payload["configuration"]["id"]
                    updated_payload["configuration"].pop("id")
                    modified_topics[topic] = updated_payload
            return modified_topics

        def upgrade_logs() -> None:
            # Alpha 3
            # Summen in Tages- und Monats-Log hinzufügen
            files = glob.glob(str(self.base_path / "data" / "daily_log") + "/*")
            files.extend(glob.glob(str(self.base_path / "data" / "monthly_log") + "/*"))
            files.sort()
            for file in files:
                with open(file, "r+") as jsonFile:
                    try:
                        content = json.load(jsonFile)
                        if isinstance(content, List):
                            try:
                                new_content = {"entries": content, "totals": get_totals(content)}
                                jsonFile.seek(0)
                                json.dump(new_content, jsonFile)
                                jsonFile.truncate()
                                log.debug(f"Format der Logdatei '{file}' aktualisiert.")
                            except Exception:
                                log.exception(f"Logfile '{file}' entspricht nicht dem Dateiformat von Alpha 3.")
                    except json.decoder.JSONDecodeError:
                        log.exception(f"Logfile '{file}' konnte nicht konvertiert werden, "
                                      "da es keine gültigen json-Daten enthält.")
                with open(file, "r+") as jsonFile:
                    try:
                        content = json.load(jsonFile)
                        for e in content["entries"]:
                            for module in e["pv"]:
                                if e["pv"][module].get("imported"):
                                    e["pv"][module]["exported"] = e["pv"][module]["imported"]
                                    e["pv"][module].pop("imported")
                        for entry in content["totals"]["pv"]:
                            if content["totals"]["pv"][entry].get("imported"):
                                content["totals"]["pv"][entry]["exported"] = content["totals"]["pv"][entry]["imported"]
                                content["totals"]["pv"][entry].pop("imported")
                        jsonFile.seek(0)
                        json.dump(content, jsonFile)
                        jsonFile.truncate()
                    except Exception:
                        log.exception(f"Logfile '{file}' konnte nicht konvertiert werden.")

        self._loop_all_received_topics(upgrade)
        upgrade_logs()
        self._append_datastore_version(0)

    def upgrade_datastore_1(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            def convert_ws_to_wh(value: float) -> float:
                return value / 3600

            def get_decoded_value(name: str) -> float:
                return decode_payload(self.all_received_topics[f"{simulation_topic}/{name}"])

            if re.search("^openWB/system/device/[0-9]+/component/[0-9]+/config$", topic) is not None:
                simulation_topic = (f"openWB/system/device/{get_index(topic)}/component/"
                                    f"{get_second_index(topic)}/simulation")
                if self.all_received_topics.get(f"{simulation_topic}/timestamp_present"):
                    modified_topics = {}
                    modified_topics[simulation_topic] = {
                        "timestamp": float(get_decoded_value("timestamp_present")),
                        "power": get_decoded_value("power_present"),
                        "imported": convert_ws_to_wh(get_decoded_value("present_imported")),
                        "exported": convert_ws_to_wh(get_decoded_value("present_exported"))
                    }
                    modified_topics[f"{simulation_topic}/timestamp_present"] = ""
                    modified_topics[f"{simulation_topic}/power_present"] = ""
                    modified_topics[f"{simulation_topic}/present_imported"] = ""
                    modified_topics[f"{simulation_topic}/present_exported"] = ""
                    return modified_topics
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(1)

    def upgrade_datastore_2(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search(
                    "openWB/vehicle/template/charge_template/[0-9]+/chargemode/scheduled_charging/plans/[0-9]+",
                    topic) is not None:
                payload = decode_payload(payload)
                if payload["limit"].get("soc"):
                    updated_payload = payload
                    updated_payload["limit"]["soc_scheduled"] = payload["limit"]["soc"]
                    updated_payload["limit"]["soc_limit"] = payload["limit"]["soc"]
                    updated_payload["limit"].pop("soc")
                    return {topic: updated_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(2)

    def upgrade_datastore_3(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search(
                    "openWB/vehicle/template/charge_template/[0-9]+/time_charging/plans/[0-9]+",
                    topic) is not None:
                payload = decode_payload(payload)
                if "limit" not in payload:
                    updated_payload = payload
                    updated_payload["limit"] = {"selected": "soc", "amount": 1000, "soc": 70}
                    return {topic: updated_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(3)

    def upgrade_datastore_4(self) -> None:
        moved_file = False
        for path in Path("/etc/mosquitto/conf.d").glob('99-bridge-openwb-*.conf'):
            run_command(["sudo", "mv", str(path), str(path).replace("conf.d", "conf_local.d")], process_exception=True)
            moved_file = True
        self._append_datastore_version(4)
        if moved_file:
            time.sleep(1)
            run_command([str(self.base_path / "runs" / "reboot.sh")], process_exception=True)

    def upgrade_datastore_5(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/chargepoint/template/[0-9]+", topic) is not None:
                payload = decode_payload(payload)
                if "max_current_single_phase" not in payload:
                    updated_payload = payload
                    updated_payload["max_current_single_phase"] = 32
                    updated_payload["max_current_multi_phases"] = 32
                    return {topic: updated_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(5)

    def upgrade_datastore_6(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/chargepoint/template/[0-9]+$", topic) is not None:
                payload = decode_payload(payload)
                if "plans" in payload["autolock"]:
                    payload["autolock"].pop("plans")
                    return {topic: payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(6)

    def upgrade_datastore_7(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/vehicle/template/ev_template/[0-9]+$", topic) is not None:
                payload = decode_payload(payload)
                if "keep_charge_active_duration" not in payload:
                    payload["keep_charge_active_duration"] = EvTemplateData().keep_charge_active_duration
                    return {topic: payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(7)

    def upgrade_datastore_8(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/chargepoint/[0-9]+/config$", topic) is not None:
                payload = decode_payload(payload)
                if "connection_module" in payload:
                    updated_payload = payload
                    try:
                        updated_payload["configuration"] = payload["connection_module"]["configuration"]
                    except KeyError:
                        updated_payload["configuration"] = {}
                    updated_payload.pop("connection_module")
                    updated_payload.pop("power_module")
                    return {topic: payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(8)

    def upgrade_datastore_9(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("^openWB/system/mqtt/bridge/[0-9]+$", topic) is not None:
                payload = decode_payload(payload)
                if payload["name"] == "openWBCloud" and "access" not in payload:
                    payload["access"] = {"partner": False}
                    log.debug("cloud bridge configuration upgraded")
                    return {topic: payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(9)

    def upgrade_datastore_10(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/vehicle/template/ev_template/[0-9]+$", topic) is not None:
                payload = decode_payload(payload)
                updated_payload = payload
                updated_payload["battery_capacity"] = payload["battery_capacity"] * 1000
                updated_payload["average_consump"] = payload["average_consump"] * 1000
                return {topic: updated_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(10)

    def upgrade_datastore_11(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/chargepoint/[0-9]+/config$", topic) is not None:
                payload = decode_payload(payload)
                if payload["type"] == "openwb_series2_satellit":
                    if "duo_num" not in payload["configuration"]:
                        payload["configuration"].update({"duo_num": 0})
                        return {topic: payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(11)

    def upgrade_datastore_12(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/vehicle/[0-9]+/soc_module/config", topic) is not None:
                payload = decode_payload(payload)
                index = get_index(topic)
                return {f"openWB/set/vehicle/{index}/soc_module/interval_config": asdict(GeneralVehicleConfig())}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(12)

    def upgrade_datastore_13(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/chargepoint/[0-9]+/config$", topic) is not None:
                updated_payload = decode_payload(payload)
                payload = decode_payload(payload)
                if payload["type"] == "internal_openwb" or payload["type"] == "external_openwb":
                    updated_payload["configuration"]["duo_num"] = payload["configuration"]["duo_num"] - 1
                    return {topic: updated_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(13)

    def upgrade_datastore_14(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/system/device/[0-9]+/config", topic) is not None:
                payload = decode_payload(payload)
                if payload["type"] == "solar_watt":
                    payload["configuration"]["ip_address"] = payload["configuration"]["ip_adress"]
                    payload["configuration"].pop("ip_adress")
                    return {topic: payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(14)

    def upgrade_datastore_15(self) -> None:
        files = glob.glob(str(self.base_path / "data" / "daily_log") + "/*")
        files.extend(glob.glob(str(self.base_path / "data" / "monthly_log") + "/*"))
        files.sort()
        for file in files:
            with open(file, "r+") as jsonFile:
                try:
                    modified = False
                    content = json.load(jsonFile)
                    for entry in content["entries"]:
                        if "sh" not in entry:
                            entry.update({"sh": {}})
                            modified = True
                    if "totals" not in content:
                        content["totals"] = {}
                        modified = True
                    if "sh" not in content["totals"]:
                        content["totals"].update({"sh": {}})
                        modified = True
                    if "names" not in content:
                        content["names"] = get_names(content["totals"], {})
                        modified = True
                    if modified:
                        jsonFile.seek(0)
                        json.dump(content, jsonFile)
                        jsonFile.truncate()
                        log.debug(f"Format der Logdatei '{file}' aktualisiert.")
                except Exception:
                    log.exception(f"Logdatei '{file}' konnte nicht konvertiert werden.")
        self._append_datastore_version(15)

    def upgrade_datastore_16(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/system/device/[0-9]+/config", topic) is not None:
                payload = decode_payload(payload)
                if payload["type"] == "powerdog":
                    index = get_index(topic)
                    modified_topics = {}
                    for topic_component, payload_component in self.all_received_topics.items():
                        if re.search(f"openWB/system/device/{index}/component/[0-9]+/config",
                                     topic_component) is not None:
                            payload_component = decode_payload(payload_component)
                            if (
                                payload_component["type"] == "counter" and
                                payload_component["configuration"].get("position_evu") is None
                            ):
                                payload_component["configuration"].update({"position_evu": False})
                                modified_topics[topic_component] = payload_component
                    return modified_topics
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(16)

    def upgrade_datastore_17(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/system/device/[0-9]+/config", topic) is not None:
                payload_device = decode_payload(payload)
                index = get_index(topic)
                if payload_device["type"] == "solarmax":
                    modified_topics = {}
                    for topic_component, payload_component in self.all_received_topics.items():
                        if re.search(f"^openWB/system/device/{index}/component/[0-9]+/config$",
                                     topic_component) is not None:
                            payload_inverter = decode_payload(payload_component)
                            if payload_inverter["type"] == "inverter":
                                payload_inverter["configuration"]["modbus_id"] = payload_device["configuration"][
                                    "modbus_id"]
                                payload_device["configuration"].pop("modbus_id")
                            modified_topics[topic] = payload_device
                            modified_topics[topic_component] = payload_inverter
                    return modified_topics
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(17)

    def upgrade_datastore_18(self) -> None:
        def convert_file(file):
            try:
                with open(file, "r+") as jsonFile:
                    modified = False
                    content = json.load(jsonFile)
                    for entry in content["entries"]:
                        if "hc" not in entry:
                            entry.update({"hc": {}})
                            modified = True
                    if modified:
                        jsonFile.seek(0)
                        json.dump(content, jsonFile)
                        jsonFile.truncate()
                        log.debug(f"Format der Logdatei '{file}' aktualisiert.")
            except FileNotFoundError:
                pass
            except Exception:
                log.exception(f"Logdatei '{file}' konnte nicht konvertiert werden.")
        convert_file(f"{str(self.base_path / 'data' / 'daily_log')}/{timecheck.create_timestamp_YYYYMMDD()}.json")
        convert_file(f"{str(self.base_path / 'data' / 'monthly_log')}/{timecheck.create_timestamp_YYYYMM()}.json")
        self._append_datastore_version(18)

    def upgrade_datastore_19(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/internal_chargepoint/[0-1]/data/parent_cp", topic) is not None:
                payload = decode_payload(payload)
                for topic_cp, payload_cp in self.all_received_topics.items():
                    payload_cp = decode_payload(payload_cp)
                    if f"openWB/chargepoint/{payload}/config" == topic_cp:
                        if payload_cp["type"] == "internal_openwb":
                            if int(get_index(topic)) == payload_cp["configuration"]["duo_num"]:
                                break
                else:
                    return {topic: None}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(19)

    def upgrade_datastore_20(self) -> None:
        max_c_socket = get_hardware_configuration_setting("max_c_socket")
        if isinstance(max_c_socket, str):
            update_hardware_configuration({"max_c_socket": int(max_c_socket)})
        elif max_c_socket is None:
            update_hardware_configuration({"max_c_socket": 32})
        self._append_datastore_version(20)

    def upgrade_datastore_21(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/vehicle/[0-9]+/soc_module/config", topic) is not None:
                config_payload = decode_payload(payload)
                index = get_index(topic)
                for interval_topic, interval_payload in self.all_received_topics.items():
                    if f"openWB/vehicle/{index}/soc_module/interval_config" == interval_topic:
                        interval_config_payload = decode_payload(interval_payload)
                        general_config = GeneralVehicleConfig(
                            request_interval_charging=interval_config_payload["request_interval_charging"],
                            request_interval_not_charging=interval_config_payload["request_interval_not_charging"],
                            request_only_plugged=interval_config_payload["request_only_plugged"])
                        break
                else:
                    general_config = GeneralVehicleConfig()
                if config_payload["type"] == "manual" and config_payload["configuration"].get("efficiency"):
                    general_config.efficiency = config_payload["configuration"]["efficiency"]*100
                    config_payload["configuration"] = {}
                return {
                    topic.replace("config", "general_config"): asdict(general_config),
                    topic: config_payload
                }
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(21)

    def upgrade_datastore_22(self) -> None:
        files = glob.glob(str(self.base_path / "data" / "charge_log") + "/*")
        files.sort()
        for file in files:
            modified = False
            with open(file, "r+") as jsonFile:
                try:
                    content = json.load(jsonFile)
                    for entry in content:
                        if entry["time"]["time_charged"].endswith(":60"):
                            entry["time"]["time_charged"] = "1:00"
                            modified = True
                    if modified:
                        jsonFile.seek(0)
                        json.dump(content, jsonFile)
                        jsonFile.truncate()
                        log.debug(f"Format des Ladeprotokolls '{file}' aktualisiert.")
                except Exception:
                    log.exception(f"Ladeprotokoll '{file}' konnte nicht aktualisiert werden.")
        self._append_datastore_version(22)

    def upgrade_datastore_23(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/system/mqtt/bridge/[0-9]+", topic) is not None:
                bridge_configuration = decode_payload(payload)
                if bridge_configuration["remote"]["is_openwb_cloud"]:
                    index = get_index(topic)
                    result = run_command(["php", "-f", str(self.base_path / "runs" / "save_mqtt.php"), index, payload],
                                         process_exception=True)
                    log.info("successfully updated configuration of bridge "
                             f"'{bridge_configuration['name']}' ({index})")
                    pub_system_message(payload, result, MessageType.SUCCESS)
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(23)

    def upgrade_datastore_24(self) -> None:
        # Wenn mehrere EV eine Fahrzeug-Vorlage nutzen, wird die Effizienz des letzten für alle in der Vorlage gesetzt.
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/vehicle/[0-9]+/soc_module/general_config", topic) is not None:
                payload = decode_payload(payload)
                index = get_index(topic)
                modified_topics = {}
                for ev_template_id_topic, ev_template_id_payload in self.all_received_topics.items():
                    if f"openWB/vehicle/{index}/ev_template" == ev_template_id_topic:
                        ev_template_id = decode_payload(ev_template_id_payload)
                        break
                for ev_template_topic, ev_template_payload in self.all_received_topics.items():
                    if f"openWB/vehicle/template/ev_template/{ev_template_id}" == ev_template_topic:
                        ev_template = decode_payload(ev_template_payload)
                        break
                if "efficiency" in payload:
                    ev_template.update({"efficiency": payload["efficiency"]})
                    payload.pop("efficiency")
                    modified_topics[topic] = payload
                modified_topics[ev_template_topic] = ev_template
                return modified_topics
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(24)

    def upgrade_datastore_25(self) -> None:
        files = glob.glob(str(self.base_path / "data" / "charge_log") + "/*")
        files.sort()
        for file in files:
            with open(file, "r+") as jsonFile:
                try:
                    content = json.load(jsonFile)
                    for entry in content:
                        entry["time"]["time_charged"] = timecheck.convert_timedelta_to_time_string(
                            datetime.timedelta(seconds=timecheck.get_difference(
                                entry["time"]["begin"], entry["time"]["end"])))
                    jsonFile.seek(0)
                    json.dump(content, jsonFile)
                    jsonFile.truncate()
                    log.debug(f"Format des Ladeprotokolls '{file}' aktualisiert.")
                except Exception:
                    log.exception(f"Ladeprotokoll '{file}' konnte nicht aktualisiert werden.")
        self._append_datastore_version(25)

    def upgrade_datastore_26(self) -> None:
        # module kostal_pico_old: rename "ip_address" in configuration to "url" as we need a complete url
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/system/device/[0-9]+/component/[0-9]+/config", topic) is not None:
                configuration_payload = decode_payload(payload)
                if configuration_payload.get("type") == "kostal_piko_old":
                    configuration_payload["configuration"].update(
                        {"url": configuration_payload["configuration"]["ip_address"]})
                    configuration_payload["configuration"].pop("ip_address")
                    # add protocol "http://" if not already specified
                    if not re.search("^https?://", configuration_payload["configuration"]["url"], re.IGNORECASE):
                        configuration_payload["configuration"]["url"] = (
                            f"http://{configuration_payload['configuration']['url']}")
                    return {topic: configuration_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(26)

    def upgrade_datastore_27(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            # add "official" flag if display theme "card" is selected
            if re.search("openWB/optional/int_display/theme", topic) is not None:
                configuration_payload = decode_payload(payload)
                if configuration_payload.get("type") == "cards":
                    configuration_payload.update({"official": True})
                    return {topic: configuration_payload}
            # add "official" flag if web theme "standard_legacy" is selected
            if re.search("openWB/general/web_theme", topic) is not None:
                configuration_payload = decode_payload(payload)
                if configuration_payload.get("type") == "standard_legacy":
                    configuration_payload.update({"official": True})
                    return {topic: configuration_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(27)

    def upgrade_datastore_28(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/vehicle/[0-9]+/soc_module/calculated_soc_state", topic) is not None:
                payload = decode_payload(payload)
                if payload.get("request_start_soc"):
                    payload.pop("request_start_soc")
                    return {topic: payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(28)

    def upgrade_datastore_29(self) -> None:
        """ moved to upgrade_datastore_32
        """
        self._append_datastore_version(29)

    def upgrade_datastore_30(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/vehicle/[0-9]+/soc_module/general_config", topic) is not None:
                payload = decode_payload(payload)
                # Zeitangabe in s
                payload["request_interval_charging"] = payload["request_interval_charging"]*60
                payload["request_interval_not_charging"] = payload["request_interval_not_charging"]*60
                return {topic: payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(30)

    def upgrade_datastore_31(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/vehicle/[0-9]+/get/soc_timestamp", topic) is not None:
                payload = decode_payload(payload)
                if payload:
                    updated_payload = datetime.datetime.strptime(payload, "%m/%d/%Y, %H:%M:%S").timestamp()
                    return {topic: updated_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(31)

    def upgrade_datastore_32(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/vehicle/template/charge_template/[0-9]+$", topic) is not None:
                payload = decode_payload(payload)
                if payload.get("et") is None:
                    updated_payload = payload
                    updated_payload.update({"et": asdict(ev.Et())})
                    return {topic: updated_payload}
            if re.search("^openWB/general/price_kwh$", topic) is not None:
                price = decode_payload(payload)/1000  # €/kWh -> €/Wh
                return {
                    "openWB/set/general/prices/bat": price,
                    "openWB/set/general/prices/grid": price,
                    "openWB/set/general/prices/pv": price
                }
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(32)

    def upgrade_datastore_33(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            # convert price from €/kWh to €/Wh
            if (re.search("openWB/general/prices/bat$", topic) is not None or
                re.search("openWB/general/prices/grid$", topic) is not None or
                    re.search("openWB/general/prices/pv$", topic) is not None):
                payload = decode_payload(payload)
                if payload > 0.01:  # entspricht 10€/kWh
                    updated_payload = payload/1000  # €/kWh -> €/Wh
                    return {topic: updated_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(33)

    def upgrade_datastore_34(self) -> None:
        def convert_file(file):
            try:
                with open(file, "r+") as jsonFile:
                    modified = False
                    content = json.load(jsonFile)
                    for e in content["entries"]:
                        if type(e["date"]) is not str:
                            old_date = datetime.datetime.fromtimestamp(e["date"])
                            # old version had a bug formatting "date" '$M' <-> '%M'
                            # e["date"] = old_date.strftime('%H:$M')
                            e["date"] = old_date.strftime('%H:%M')
                            modified = True
                        if type(e["timestamp"]) is float:
                            e["timestamp"] = int(e["timestamp"])
                            modified = True
                    if modified:
                        jsonFile.seek(0)
                        json.dump(content, jsonFile)
                        jsonFile.truncate()
                        log.debug(f"Format der Logdatei '{file}' aktualisiert.")
            except FileNotFoundError:
                pass
            except Exception:
                log.exception(f"Logfile '{file}' konnte nicht konvertiert werden.")

        files = glob.glob(str(self.base_path / "data" / "daily_log") + "/*")
        files.sort()
        for file in files:
            convert_file(file)
        # next upgrade only fixes a bug introduced in an earlier version of this method
        # so we can skip upgrade_datastore_35() if this fixed version has run
        self._append_datastore_version(35)

    def upgrade_datastore_35(self) -> None:
        def convert_file(file):
            try:
                with open(file, "r+") as jsonFile:
                    modified = False
                    content = json.load(jsonFile)
                    for e in content["entries"]:
                        if type(e["date"]) is str and '$M' in e["date"]:
                            old_timestamp = datetime.datetime.fromtimestamp(e["timestamp"])
                            e["date"] = old_timestamp.strftime('%H:%M')
                            modified = True
                    if modified:
                        jsonFile.seek(0)
                        json.dump(content, jsonFile)
                        jsonFile.truncate()
                        log.debug(f"Format der Logdatei '{file}' aktualisiert.")
            except FileNotFoundError:
                pass
            except Exception:
                log.exception(f"Logfile '{file}' konnte nicht konvertiert werden.")
        files = glob.glob(str(self.base_path / "data" / "daily_log") + "/*")
        files.sort()
        for file in files:
            convert_file(file)
        self._append_datastore_version(35)

    # def upgrade_datastore_36(self) -> None:
    #     if hardware_configuration.get_hardware_configuration_setting("ripple_control_receiver_configured", False):
    #         Pub().pub("openWB/set/general/ripple_control_receiver/module", dataclass_utils.asdict(GpioRcr()))
    #     hardware_configuration.remove_setting_hardware_configuration("ripple_control_receiver_configured")
    #     self._append_datastore_version(36)

    def upgrade_datastore_37(self) -> None:
        def collect_names(topic: str, payload) -> None:
            if re.search("^openWB/vehicle/[0-9]+/name$", topic) is not None:
                payload = decode_payload(payload)
                names[f"ev{get_index(topic)}"] = payload
            elif re.search("^openWB/chargepoint/[0-9]+/config$", topic) is not None:
                payload = decode_payload(payload)
                names[f"cp{get_index(topic)}"] = payload["name"]
            elif re.search("^openWB/system/device/[0-9]+/component/[0-9]+/config$", topic) is not None:
                payload = decode_payload(payload)
                if "inverter" in payload["type"]:
                    prefix = "pv"
                elif "counter" in payload["type"]:
                    prefix = "counter"
                else:
                    prefix = payload["type"]
                names[f"{prefix}{get_second_index(topic)}"] = payload["name"]
            elif re.search("^openWB/LegacySmartHome/config/get/Devices/[0-9]+/device_name$", topic) is not None:
                names[f"sh{get_index(topic)}"] = decode_payload(payload)

        def convert_file(file):
            log.debug(f"Prüfe Logdatei '{file}'")
            try:
                with open(file, "r+") as jsonFile:
                    content: dict = json.load(jsonFile)
                    new_names = get_names(content["entries"][-1], {}, names)
                    if new_names != content["names"]:
                        content["names"] = new_names
                        jsonFile.seek(0)
                        json.dump(content, jsonFile)
                        jsonFile.truncate()
                        log.debug(f"Format der Logdatei '{file}' aktualisiert.")
            except FileNotFoundError:
                pass
            except Exception:
                log.exception(f"Logfile '{file}' konnte nicht konvertiert werden.")
        names = {}
        self._loop_all_received_topics(collect_names)
        files = glob.glob(str(self.base_path / "data" / "daily_log") + "/*")
        files.extend(glob.glob(str(self.base_path / "data" / "monthly_log") + "/*"))
        files.sort()
        for file in files:
            convert_file(file)
        self._append_datastore_version(37)

    def upgrade_datastore_38(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/chargepoint/[0-9]+/set/log$", topic) is not None:
                payload = decode_payload(payload)
                if isinstance(payload["timestamp_start_charging"], str):
                    converted_timestamp = datetime.datetime.strptime(
                        payload["timestamp_start_charging"], "%m/%d/%Y, %H:%M:%S").timestamp()
                    updated_payload = payload
                    updated_payload.update({"timestamp_start_charging": converted_timestamp})
                    return {topic: updated_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(38)

    def upgrade_datastore_39(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/system/device/[0-9]+/config", topic) is not None:
                payload = decode_payload(payload)
                if payload.get("type") == "alpha_ess" and "port" not in payload["configuration"]:
                    if payload["configuration"]["source"] == 1:
                        payload["configuration"].update({"port": 502})
                if payload.get("type") == "kostal_plenticore" and "port" not in payload["configuration"]:
                    payload["configuration"].update({"port": 1502})
                if payload.get("type") == "saxpower" and "port" not in payload["configuration"]:
                    payload["configuration"].update({"port": 3600})
                # modules with port 502
                modified_modules = ["powerdog", "carlo_gavazzi", "e3dc", "good_we",
                                    "huawei", "huawei_smartlogger", "janitza", "kostal_sem", "qcells",
                                    "siemens", "siemens_sentron", "sma_sunny_boy", "sma_sunny_island",
                                    "solarmax", "solax", "studer", "varta", "victron"]
                for i in modified_modules:
                    if payload.get("type") == i and "port" not in payload["configuration"]:
                        payload["configuration"].update({"port": 502})
                Pub().pub(topic, payload)
        self._loop_all_received_topics(upgrade)
        Pub().pub("openWB/system/datastore_version", 40)

    def upgrade_datastore_40(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/system/device/[0-9]+", topic) is not None:
                payload = decode_payload(payload)
                # Module mit separater Modbus ID für jede Komponente
                if payload.get("name") == "Sma Sunny Boy/Tripower Speicher"\
                        and "modbus_id" not in payload["configuration"]:
                    payload["configuration"].update({"modbus_id": 3})
                if payload.get("name") == "Sma Sunny Boy Smart Energy Speicher"\
                        and "modbus_id" not in payload["configuration"]:
                    payload["configuration"].update({"modbus_id": 3})
                if payload.get("name") == "Sma Sunny Boy/Tripower Zähler"\
                        and "modbus_id" not in payload["configuration"]:
                    payload["configuration"].update({"modbus_id": 3})
                if payload.get("name") == "Sma Sunny Boy/Tripower Wechselrichter"\
                        and "modbus_id" not in payload["configuration"]:
                    if payload.get("configuration").get("version") == 1:
                        payload["configuration"].update({"modbus_id": 1})
                    elif payload.get("configuration").get("version") == 2:
                        payload["configuration"].update({"modbus_id": 2})
                    else:
                        payload["configuration"].update({"modbus_id": 3})
                if payload.get("name") == "SMA Sunny Island Speicher" and "modbus_id" not in payload["configuration"]:
                    payload["configuration"].update({"modbus_id": 3})

                # Module mit Modbus ID=1 für Gerät (alle Komponenten haben die gleiche ID)
                modified_modules = ["powerdog", "carlo_gavazzi", "e3dc",
                                    "janitza", "siemens", "siemens_sentron", "varta"]
                for i in modified_modules:
                    if payload.get("type") == i and "modbus_id" not in payload["configuration"]:
                        payload["configuration"].update({"modbus_id": 1})

                # Module mit spezieller Modbus ID für Gerät
                if payload.get("type") == "alpha_ess" and "modbus_id" not in payload["configuration"]:
                    payload["configuration"].update({"modbus_id": 85})
                if payload.get("type") == "kostal_plenticore" and "modbus_id" not in payload["configuration"]:
                    payload["configuration"].update({"modbus_id": 71})
                if payload.get("type") == "kostal_sem" and "modbus_id" not in payload["configuration"]:
                    payload["configuration"].update({"modbus_id": 71})
                if payload.get("type") == "saxpower" and "modbus_id" not in payload["configuration"]:
                    payload["configuration"].update({"modbus_id": 64})

                Pub().pub(topic, payload)
        self._loop_all_received_topics(upgrade)
        Pub().pub("openWB/system/datastore_version", 41)

    def upgrade_datastore_41(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if "openWB/general/chargemode_config/pv_charging/bat_prio" == topic:
                old_bat_prio = decode_payload(payload)
                for mode_topic, mode_payload in self.all_received_topics.items():
                    if ("openWB/general/chargemode_config/pv_charging/charging_power_reserve" == mode_topic and
                            decode_payload(mode_payload) == 0 and old_bat_prio is False):
                        return {"openWB/general/chargemode_config/pv_charging/bat_mode": "ev_mode"}
                    elif ("openWB/general/chargemode_config/pv_charging/rundown_power" == mode_topic and
                            decode_payload(mode_payload) == 0 and old_bat_prio):
                        return {"openWB/general/chargemode_config/pv_charging/bat_mode": "bat_mode"}
                else:
                    return {"openWB/general/chargemode_config/pv_charging/bat_mode": "min_soc_bat_mode"}
            elif "openWB/general/chargemode_config/pv_charging/rundown_soc" == topic:
                return {"openWB/general/chargemode_config/pv_charging/min_bat_soc": decode_payload(payload)}
            elif "openWB/general/chargemode_config/pv_charging/rundown_power" == topic:
                return {"openWB/general/chargemode_config/pv_charging/bat_power_discharge": decode_payload(payload)}
            elif "openWB/general/chargemode_config/pv_charging/charging_power_reserve" == topic:
                return {"openWB/general/chargemode_config/pv_charging/bat_power_reserve": decode_payload(payload)}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(41)

    def upgrade_datastore_42(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if "openWB/general/chargemode_config/pv_charging/bat_power_discharge" == topic:
                return {"openWB/general/chargemode_config/pv_charging/bat_power_discharge_active": decode_payload(
                    payload) > 0}
            elif "openWB/general/chargemode_config/pv_charging/bat_power_reserve" == topic:
                return {"openWB/general/chargemode_config/pv_charging/bat_power_reserve_active": decode_payload(
                    payload) > 0}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(42)

    def upgrade_datastore_43(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/system/device/[0-9]+", topic) is not None:
                device = decode_payload(payload)
                if device.get("type") == "sungrow" and "version" not in device["configuration"]:
                    device_id = get_index(topic)
                    device_name = device.get("name")
                    version = None
                    inverter_id = None
                    battery_id = None
                    hierarchy = None
                    for other_topic, other_payload in self.all_received_topics.items():
                        if re.search(f"openWB/system/device/{device_id}/component/[0-9]+", other_topic) is not None:
                            component = decode_payload(other_payload)
                            component_id = int(get_second_index(other_topic))
                            if component.get("type") == ComponentType.COUNTER.value \
                               and "version" in component["configuration"]:
                                version = component['configuration']['version']
                                log.debug(f"Version {version} found for device {device_id} '{device_name}'")
                            elif component.get("type") == ComponentType.BAT.value:
                                battery_id = component_id
                            elif component.get("type") == ComponentType.INVERTER.value:
                                inverter_id = component_id
                        elif re.search("openWB/counter/get/hierarchy", other_topic) is not None:
                            hierarchy = decode_payload(other_payload)

                    if battery_id or version == Version.SH:
                        # Assume an SH_WiNet if hybrid inverter, this is compatible to SH_LAN (but not vice versa)
                        version = Version.SH_winet_dongle
                    elif not version:
                        # Assume an SG_WiNet version as default if no battery or version from counter found
                        version = Version.SG_winet_dongle
                    log.debug(f"Setting version {version} for device {device_id} '{device_name}'")
                    device["configuration"].update({"version": version})
                    Pub().pub(topic, device)
                    pub_system_message(device, f"Die Konfiguration von '{device_name}' wurde aktualisiert. "
                                       f"Bitte in den Geräteeinstellungen sicherstellen, dass Version "
                                       f"'{Version(version).name}' korrekt ist", MessageType.INFO)

                    if battery_id and inverter_id and hierarchy:
                        _counter_all = counter_all.CounterAll()
                        _counter_all.data.get.hierarchy = hierarchy
                        _counter_all.hierarchy_remove_item(battery_id)
                        _counter_all.hierarchy_add_item_below(battery_id, ComponentType.BAT, inverter_id)
                        log.debug(f"Moved battery {battery_id} below inverter {inverter_id} in hierarchy")
                        Pub().pub("openWB/counter/get/hierarchy", _counter_all.data.get.hierarchy)

        self._loop_all_received_topics(upgrade)
        Pub().pub("openWB/system/datastore_version", 44)

    def upgrade_datastore_44(self) -> None:
        try:
            corrupt_days = ["20240620", "20240619", "20240618"]
            for topic, payload in self.all_received_topics.items():
                if topic == "openWB/counter/get/hierarchy":
                    top_entry = decode_payload(payload)[0]
                    if top_entry["type"] != "counter":
                        raise Exception("First item in hierarchy must be a counter")
                    evu_counter_str = f"counter{top_entry['id']}"
            for corrupt_day in corrupt_days:
                try:
                    filepath = f"{self.base_path}/data/daily_log/{corrupt_day}.json"
                    with open(filepath, "r") as jsonFile:
                        content = json.load(jsonFile)
                    for entry in content["entries"]:
                        for counter_entry in entry["counter"]:
                            if evu_counter_str == counter_entry and entry["counter"][counter_entry]["grid"] is False:
                                entry["counter"][counter_entry]["grid"] = True
                                break
                        else:
                            log.debug("all grid: False-bug does not exist in this installation")
                            return
                    write_and_check(filepath, content)
                except Exception:
                    log.exception(f"Logdatei '{filepath}' konnte nicht konvertiert werden.")
            try:
                filepath = f"{self.base_path}/data/monthly_log/202406.json"
                with open(filepath, "r") as jsonFile:
                    content = json.load(jsonFile)
                for entry in content["entries"]:
                    if entry["date"] in corrupt_days:
                        for counter_entry in entry["counter"]:
                            if evu_counter_str == counter_entry:
                                entry["counter"][counter_entry]["grid"] = True
                                break
                write_and_check(filepath, content)
            except Exception:
                log.exception(f"Logdatei '{filepath}' konnte nicht konvertiert werden.")
        except Exception:
            log.exception("Fehler beim Konvertieren der Logdateien")
        self._append_datastore_version(44)

    def upgrade_datastore_45(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("^openWB/general/chargemode_config/pv_charging/phase_switch_delay$", topic) is not None:
                delay = decode_payload(payload)
                return {
                    "openWB/general/chargemode_config/phase_switch_delay": delay,
                }
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(45)

    def upgrade_datastore_46(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/vehicle/template/charge_template/[0-9]+$", topic) is not None:
                payload = decode_payload(payload)
                if "disable_after_unplug" in payload:
                    updated_payload = payload
                    payload.pop("disable_after_unplug")
                    return {topic: updated_payload}
            if re.search("openWB/chargepoint/template/[0-9]+$", topic) is not None:
                payload = decode_payload(payload)
                if "rfid_enabling" in payload:
                    updated_payload = payload
                    updated_payload["rfid_enabling"] = {}
                    payload.pop("rfid_enabling")
                    return {topic: updated_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(46)

    def upgrade_datastore_47(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/chargepoint/template/[0-9]+$", topic) is not None:
                payload = decode_payload(payload)
                if "disable_after_unplug" not in payload:
                    updated_payload = payload
                    updated_payload.update({"disable_after_unplug": False})
                    return {topic: updated_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(47)

    def upgrade_datastore_48(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/system/device/[0-9]+", topic) is not None:
                payload = decode_payload(payload)
                # update version and firmware of GoodWe
                if payload.get("type") == "good_we" and "version" not in payload["configuration"]:
                    payload["configuration"].update({"firmware": 8})
                    payload["configuration"].update({"version": GoodWeVersion.V_1_7})
                Pub().pub(topic, payload)
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(48)

    def upgrade_datastore_49(self) -> None:
        Pub().pub("openWB/system/installAssistantDone", True)
        self.all_received_topics.update({"openWB/system/installAssistantDone": "true"})
        Pub().pub("openWB/system/datastore_version", 50)

    def upgrade_datastore_50(self) -> None:
        # es gibt noch Topics von gelöschten Komponenten unter openWB/(counter|pv|bat)/[0-9], aber keine Konfiguration
        # zu den Komponenten.
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/(counter|pv|bat)/[0-9]+", topic) is not None:
                for component_topic in self.all_received_topics.keys():
                    if re.search("openWB/system/device/[0-9]+/component/[0-9]+/config$", component_topic) is not None:
                        if get_second_index(component_topic) == get_index(topic):
                            return
                else:
                    return {topic: ""}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(50)

    def upgrade_datastore_51(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/system/device/[0-9]+", topic) is not None:
                payload = decode_payload(payload)
                # remove device type of deye
                if payload.get("type") == "deye" and "device_type" in payload["configuration"]:
                    payload["configuration"].pop("device_type")
                Pub().pub(topic, payload)
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(51)

    def upgrade_datastore_52(self) -> None:
        # PR reverted
        self._append_datastore_version(52)

    def upgrade_datastore_53(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if "openWB/optional/int_display/theme" == topic:
                configuration_payload = decode_payload(payload)
                if configuration_payload.get("type") == "cards":
                    if configuration_payload["configuration"].get("enable_energy_flow_view") is None:
                        configuration_payload["configuration"].update({
                            "enable_energy_flow_view": True,
                        })
                    if configuration_payload["configuration"].get("enable_dashboard_card_vehicles") is None:
                        configuration_payload["configuration"].update({
                            "enable_dashboard_card_vehicles": True,
                        })
                    if configuration_payload["configuration"].get("simple_charge_point_view") is None:
                        configuration_payload["configuration"].update({
                            "simple_charge_point_view": True,
                        })
                    return {topic: configuration_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(53)

    def upgrade_datastore_54(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if "openWB/counter/config/reserve_for_less_charging" == topic:
                payload = decode_payload(payload)
                return {"openWB/counter/config/consider_less_charging": payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(54)

    def upgrade_datastore_55(self) -> None:
        if hardware_configuration.exists_hardware_configuration_setting("dc_charging") is False:
            hardware_configuration.update_hardware_configuration({"dc_charging": False})

        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/chargepoint/template/[0-9]+", topic) is not None:
                payload = decode_payload(payload)
                if "charging_type" not in payload:
                    updated_payload = payload
                    updated_payload["charging_type"] = ChargingType.AC.value
                    return {topic: updated_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(55)

    def upgrade_datastore_56(self) -> None:
        # es gibt noch Topics von Komponenten gelöschter Geräte
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/system/device/[0-9]+/component/[0-9]+", topic) is not None:
                device_index = get_index(topic)
                for device_topic in self.all_received_topics.keys():
                    if f"openWB/system/device/{device_index}/config" == device_topic:
                        return
                else:
                    log.debug(f"Entferne Topic von gelöschter Komponente {topic}")
                    return {topic: ""}
            elif re.search("openWB/(counter|pv|bat)/[0-9]+", topic) is not None:
                for component_topic in self.all_received_topics.keys():
                    if re.search(f"openWB/system/device/[0-9]+/component/{get_index(topic)}",
                                 component_topic) is not None:
                        device_index = get_index(component_topic)
                        if f"openWB/system/device/{device_index}/config" in self.all_received_topics.keys():
                            return
                else:
                    log.debug(f"Entferne Topic von gelöschter Komponente {topic}")
                    return {topic: ""}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(56)

    def upgrade_datastore_57(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/system/device/[0-9]+", topic) is not None:
                payload = decode_payload(payload)
                # add factor for existing SolarEdge externel inverter
                if payload.get("type") == "external_inverter"\
                        and "factor" not in payload["configuration"]:
                    payload["configuration"].update({"factor": 1})
                Pub().pub(topic, payload)
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(57)

    def upgrade_datastore_58(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            # add manufacturer and model to vehicles
            if re.search("openWB/vehicle/[0-9]+/name", topic) is not None:
                vehicle_info_topic = topic.replace("/name", "/info")
                if vehicle_info_topic not in self.all_received_topics:
                    return {vehicle_info_topic: {"manufacturer": None, "model": None}}
            # add manufacturer and model to components
            if re.search("openWB/system/device/[0-9]+/component/[0-9]+/config", topic) is not None:
                config_payload = decode_payload(payload)
                if "info" not in config_payload:
                    config_payload.update({"info": {"manufacturer": None, "model": None}})
                    return {topic: config_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(58)

    def upgrade_datastore_59(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/system/device/[0-9]+/config", topic) is not None:
                # add "vendor" to devices
                device_config = decode_payload(payload)
                # defaults to vendor = type
                device_vendor = device_config.get("type")
                # 1. generic devices
                if device_config.get("type") in ["http", "json", "mqtt", "virtual"]:
                    device_vendor = "generic"
                # 2. openWB
                if device_config.get("type").startswith("openwb_"):
                    device_vendor = "openwb"
                # 3. huawei
                elif device_config.get("type").startswith("huawei"):
                    device_vendor = "huawei"
                # 4. kostal
                elif device_config.get("type").startswith("kostal"):
                    device_vendor = "kostal"
                # 5. Siemens
                elif device_config.get("type").startswith("siemens"):
                    device_vendor = "siemens"
                # 6 sma
                elif device_config.get("type").startswith("sma_"):
                    device_vendor = "sma"
                elif device_config.get("type") == "sonnenbatterie":
                    device_vendor = "sonnen"
                elif device_config.get("type") == "azzurro_sofar":
                    device_config.update({"type": "sofar"})
                    device_vendor = "sofar"
                # add "vendor" to device
                if "vendor" not in device_config:
                    device_config.update({"vendor": device_vendor})
                    log.debug(f"Added vendor '{device_vendor}' to device '{device_config['name']}'")
                    log.debug(f"Device configuration: {device_config}")
                    return {topic: device_config}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(59)

    def upgrade_datastore_60(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/system/device/[0-9]+", topic) is not None:
                payload = decode_payload(payload)
                # remove shelly generation
                if payload.get("type") == "shelly" and "generation" in payload["configuration"]:
                    payload["configuration"].pop("generation")
                # add factor
                if payload.get("type") == "shelly" and "factor" not in payload["configuration"]:
                    payload["configuration"].update({"factor": -1})
                Pub().pub(topic, payload)
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(60)

    def upgrade_datastore_61(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/counter/[0-9]+/config/max_total_power", topic) is not None:
                index = get_index(topic)
                if f"openWB/counter/{index}/config/max_power_errorcase" not in self.all_received_topics.keys():
                    max_power_errorcase = get_counter_default_config()["max_power_errorcase"]
                    return {f"openWB/counter/{index}/config/max_power_errorcase": max_power_errorcase}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(61)

    def upgrade_datastore_62(self) -> None:
        pub_system_message(
            {}, "Bei einem Zählerausfall werden nun 7kW für diesen Zähler freigegeben. Bisher wurde im "
            "Fehlerfall die Ladung gestoppt. Du kannst die maximale Leistung im Fehlerfall für jeden Zähler"
            " unter Einstellungen -> Konfiguration -> Lastmanagement anpassen.", MessageType.WARNING)
        self._append_datastore_version(62)

    def upgrade_datastore_63(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/bat/[0-9]+/get/power", topic) is not None:
                index = get_index(topic)
                if f"openWB/bat/{index}/get/power_limit_controllable" not in self.all_received_topics.keys():
                    return {f"openWB/bat/{index}/get/power_limit_controllable": False}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(63)

    def upgrade_datastore_64(self) -> None:
        pub_system_message(
            {}, 'Garantieverlängerung für die openWB verfügbar -> '
            '<a href="https://wb-solution.de/shop/">https://wb-solution.de/shop/</a>',
            MessageType.INFO)
        self._append_datastore_version(64)

    def upgrade_datastore_65(self) -> None:
        # sungrow version fixed in upgrade_datastore_71
        self._append_datastore_version(65)

    def upgrade_datastore_66(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/system/device/[0-9]+", topic) is not None:
                payload = decode_payload(payload)
                # add type
                if payload.get("type") == "huawei" and "type" not in payload["configuration"]:
                    payload["configuration"].update({"type": "s_dongle"})
                Pub().pub(topic, payload)
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(66)

    def upgrade_datastore_67(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if "openWB/general/chargemode_config/phase_switch_delay" == topic:
                if decode_payload(payload) < 5:
                    return {"openWB/general/chargemode_config/phase_switch_delay": 5}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(67)

    def upgrade_datastore_68(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/system/device/[0-9]+", topic) is not None:
                payload = decode_payload(payload)
                index = get_index(topic)
                if payload.get("type") == "discovergy":
                    for component_topic, component_payload in self.all_received_topics.items():
                        if re.search(f"openWB/system/device/{index}/component/[0-9]+/config",
                                     component_topic) is not None:
                            config_payload = decode_payload(component_payload)
                            if "info" not in config_payload:
                                config_payload.update({"info": {"manufacturer": None, "model": None}})
                                return {component_topic: config_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(68)

    def upgrade_datastore_69(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if (re.search("openWB/vehicle/template/charge_template/[0-9]+/chargemode/scheduled_charging/plans/[0-9]+",
                          topic) is not None or
                    re.search("openWB/vehicle/template/charge_template/[0-9]+/time_charging/plans/[0-9]+",
                              topic) is not None):
                payload = decode_payload(payload)
                payload["id"] = int(get_second_index(topic))
                return {topic: payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(69)

    def upgrade_datastore_70(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/vehicle/[0-9]+/soc_module/config", topic) is not None:
                payload = decode_payload(payload)
                # replace smarteq soc module by no_module
                if payload.get("type") == "smarteq":
                    payload = NO_MODULE
                return {topic: payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(70)

    def upgrade_datastore_71(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/system/device/[0-9]+", topic) is not None:
                payload = decode_payload(payload)
                # update firmware of Sungrow
                if payload.get("type") == "sungrow":
                    if "firmware" not in payload["configuration"]:
                        payload["configuration"].update({"firmware": "v1"})
                    elif payload["configuration"].get("firmware") == "v111":
                        payload["configuration"]["firmware"] = "v1"
                    elif payload["configuration"].get("firmware") == "v112":
                        payload["configuration"]["firmware"] = "v2"
                return {topic: payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(71)

    def upgrade_datastore_72(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/vehicle/[0-9]+/soc_module/config", topic) is not None:
                payload = decode_payload(payload)
                # replace bmw soc module by no_module
                if payload.get("type") == "bmw":
                    payload = NO_MODULE
                return {topic: payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(72)

    def upgrade_datastore_73(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            # add manufacturer and model to components
            if re.search("openWB/system/device/[0-9]+/component/[0-9]+/config", topic) is not None:
                config_payload = decode_payload(payload)
                if "info" not in config_payload:
                    config_payload.update({"info": {"manufacturer": None, "model": None}})
                    return {topic: config_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(73)

    def upgrade_datastore_74(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/system/device/[0-9]+", topic) is not None:
                payload = decode_payload(payload)
                # update firmware of Sungrow
                if payload.get("type") == "solax":
                    if "version" not in payload["configuration"]:
                        payload["configuration"].update({"version": "g3"})
                return {topic: payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(74)

    def upgrade_datastore_75(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if "openWB/general/ripple_control_receiver/module" == topic:
                payload = decode_payload(payload)
                if payload["type"] is not None:
                    if payload["type"] == "gpio":
                        dev = importlib.import_module(".io_devices.add_on.api", "modules")
                    else:
                        dev = importlib.import_module(".io_devices."+payload["type"]+".api", "modules")
                    io_device = dev.device_descriptor.configuration_factory()

                    action = RippleControlReceiverSetup()
                    for cp_topic in self.all_received_topics.keys():
                        if re.search("openWB/chargepoint/[0-9]+/config", cp_topic) is not None:
                            action.configuration.devices.append([f"cp{int(get_index(cp_topic))}"])
                    action.configuration.io_device = 0

                    if payload["type"] == "dimm_kit":
                        io_device.configuration.host = payload["configuration"]["ip_address"]
                        io_device.configuration.port = payload["configuration"]["port"]
                        io_device.configuration.modbus_id = payload["configuration"]["modbus_id"]
                        # Wenn mindestens ein Kontakt offen ist, wird die Ladung gesperrt. Wenn beide Kontakte
                        # geschlossen sind, darf geladen werden.
                        action.configuration.input_pattern = [
                            {"value": 0, "input_matrix": {"DI1": False, "DI2": False}},
                            {"value": 0, "input_matrix": {"DI1": False, "DI2": True}},
                            {"value": 0, "input_matrix": {"DI1": True, "DI2": False}},
                            {"value": 1, "input_matrix": {"DI1": True, "DI2": True}}]
                    elif payload["type"] == "gpio":
                        io_device.configuration.host = "localhost"
                        # Wenn mindestens ein Kontakt geschlossen ist, wird die Ladung gesperrt. Wenn beide Kontakt
                        # offen sind, darf geladen werden.
                        action.configuration.input_pattern = [
                            {"value": 1, "input_matrix": {"RSE1": False, "RSE2": False}},
                            {"value": 0, "input_matrix": {"RSE1": False, "RSE2": True}},
                            {"value": 0, "input_matrix": {"RSE1": True, "RSE2": False}},
                            {"value": 0, "input_matrix": {"RSE1": True, "RSE2": True}}]

                    return {'openWB/system/io/0/config': asdict(io_device),
                            'openWB/io/action/0/config': asdict(action)}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(75)

    def upgrade_datastore_76(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/chargepoint/[0-9]+/control_parameter/limit", topic) is not None:
                return {topic: asdict(LoadmanagementLimit(None,  None))}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(76)

    def upgrade_datastore_77(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            # add "official" flag to selected backup cloud
            if re.search("openWB/system/backup_cloud/config", topic) is not None:
                configuration_payload = decode_payload(payload)
                if configuration_payload.get("type") == "nextcloud":
                    configuration_payload.update({"official": True})
                    return {topic: configuration_payload}
            # add "official" flag to selected electricity tariff provider
            if re.search("openWB/optional/ep/flexible_tariff/provider", topic) is not None:
                configuration_payload = decode_payload(payload)
                official_providers = ["awattar", "energycharts", "rabot", "tibber", "voltego"]
                if configuration_payload.get("type") in official_providers:
                    configuration_payload.update({"official": True})
                    return {topic: configuration_payload}
            # add "official" flag to selected monitoring module
            if re.search("openWB/optional/monitoring/config", topic) is not None:
                configuration_payload = decode_payload(payload)
                if configuration_payload.get("type") == "zabbix":
                    configuration_payload.update({"official": True})
                    return {topic: configuration_payload}
            # add "official" flag to selected vehicle modules
            if re.search("openWB/vehicle/[0-9]+/soc_module/config", topic) is not None:
                configuration_payload = decode_payload(payload)
                official_vehicle_modules = ["http", "json", "manual", "mqtt", "tronity"]
                if configuration_payload.get("type") in official_vehicle_modules:
                    configuration_payload.update({"official": True})
                    return {topic: configuration_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(77)

    def upgrade_datastore_78(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            for topic, payload in self.all_received_topics.items():
                if (re.search("openWB/system/device/[0-9]+", topic) is not None or
                        re.search("openWB/chargepoint/[0-9]+/config", topic) is not None):
                    payload = decode_payload(payload)
                    if payload.get("type") == "mqtt":
                        pub_system_message(
                            {}, "Die Topics für MQTT-Komponenten und MQTT-Ladepunkte wurden angepasst. Bitte "
                            "aktualisiere die Topics in Deinen angebundenen (Smarthome-)Systemen.", MessageType.WARNING)
                        # Nachricht nur einmal senden
                        break
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(78)

    def upgrade_datastore_79(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            # Simcount-Topic löschen, damit ein neuer Simcount mit dem akutellen Zählerstand des virtuellen Zählers
            # gestartet wird. Akutell ist nur der feste Verbrauch im Simcount.
            if re.search("openWB/system/device/[0-9]+/config", topic) is not None:
                device_config = decode_payload(payload)
                if device_config.get("type") == "virtual":
                    for component_topic, component_payload in self.all_received_topics.items():
                        if re.search(f"openWB/system/device/{device_config['id']}/component/[0-9]+/config",
                                     component_topic):
                            component_config = decode_payload(component_payload)
                            if "counter" == component_config["type"]:
                                return {(f"openWB/system/device/{device_config['id']}/component/"
                                         f"{component_config['id']}/simulation"): ""}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(79)

    # moved and corrected to 87
    def upgrade_datastore_80(self) -> None:
        self._append_datastore_version(80)

    def upgrade_datastore_81(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/chargepoint/[0-9]+/config", topic) is not None:
                topics = {}
                payload = decode_payload(payload)
                index = get_index(topic)
                charge_template_id = decode_payload(
                    self.all_received_topics[f'openWB/vehicle/{payload["ev"]}/charge_template'])
                for template_topic, template_payload in self.all_received_topics.items():
                    if f'openWB/vehicle/template/charge_template/{charge_template_id}' in template_topic:
                        topics.update(
                            {template_topic.replace(f'openWB/vehicle/template/charge_template/{charge_template_id}',
                                                    f"openWB/chargepoint/{index}/set/charge_template"):
                             decode_payload(template_payload)})
                return topics
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(81)

    def upgrade_datastore_82(self) -> None:
        def upgrade(topic: str, payload) -> None:
            def get_new_phases_to_use(topic) -> int:
                return min(max_phases_ev, decode_payload(self.all_received_topics[topic]))
            topics = {}
            if re.search("openWB/vehicle/template/charge_template/[0-9]+$", topic) is not None:
                index = int(get_index(topic))
                # Die Phasenauswahl im Fahrzeugprofil entfällt mit der Phaseneinstellung im Ladeprofil anstelle der
                # globalen Phasen.
                max_phases_ev = 3
                for ev_topic, ev_payload in self.all_received_topics.items():
                    if re.search("openWB/vehicle/[0-9]+/charge_template$", ev_topic) is not None:
                        assigned_charge_template = decode_payload(ev_payload)
                        if assigned_charge_template == index:
                            ev_index = get_index(ev_topic)
                            ev_template_id = decode_payload(
                                self.all_received_topics[f"openWB/vehicle/{ev_index}/ev_template"])
                            ev_phases = decode_payload(
                                self.all_received_topics[
                                    f"openWB/vehicle/template/ev_template/{ev_template_id}"])["max_phases"]
                            if ev_phases == 1:
                                max_phases_ev = ev_phases

                payload = decode_payload(payload)
                charge_template = copy.deepcopy(payload)
                charge_template["chargemode"]["eco_charging"] = asdict(EcoCharging())
                if payload["chargemode"]["selected"] == "standby":
                    charge_template["chargemode"]["selected"] = "stop"
                if payload["et"]["active"] is True:
                    charge_template["chargemode"]["eco_charging"]["max_price"] = payload["et"]["max_price"]
                    charge_template["chargemode"]["eco_charging"]["limit"] = copy.deepcopy(
                        payload["chargemode"]["instant_charging"]["limit"])
                    if payload["chargemode"]["selected"] == "instant_charging":
                        charge_template["chargemode"]["selected"] = "eco_charging"
                charge_template["chargemode"]["eco_charging"]["phases_to_use"] = get_new_phases_to_use(
                    "openWB/general/chargemode_config/instant_charging/phases_to_use")
                charge_template["chargemode"]["instant_charging"]["phases_to_use"] = get_new_phases_to_use(
                    "openWB/general/chargemode_config/instant_charging/phases_to_use")
                charge_template["chargemode"]["pv_charging"]["phases_to_use"] = get_new_phases_to_use(
                    "openWB/general/chargemode_config/pv_charging/phases_to_use")
                charge_template["chargemode"]["pv_charging"]["phases_to_use_min_soc"] = min(max_phases_ev, 3)
                charge_template["chargemode"]["pv_charging"]["limit"] = asdict(Limit())
                if payload["chargemode"]["pv_charging"]["max_soc"] == 101:
                    charge_template["chargemode"]["pv_charging"]["limit"]["selected"] = "none"
                else:
                    charge_template["chargemode"]["pv_charging"]["limit"]["selected"] = "soc"
                    charge_template["chargemode"]["pv_charging"]["limit"]["soc"] = payload[
                        "chargemode"]["pv_charging"]["max_soc"]
                charge_template["chargemode"]["pv_charging"].pop("max_soc")
                topics.update({topic: charge_template})

                for scheduled_plan_topic, scheduled_plan_payload in self.all_received_topics.items():
                    if re.search(f"openWB/vehicle/template/charge_template/{index}"
                                 "/chargemode/scheduled_charging/plans/[0-9]+$", scheduled_plan_topic) is not None:
                        scheduled_plan = copy.deepcopy(decode_payload(scheduled_plan_payload))
                        scheduled_plan["phases_to_use"] = get_new_phases_to_use(
                            "openWB/general/chargemode_config/scheduled_charging/phases_to_use")
                        scheduled_plan["phases_to_use_pv"] = get_new_phases_to_use(
                            "openWB/general/chargemode_config/scheduled_charging/phases_to_use_pv")
                        scheduled_plan["et_active"] = payload["et"]["active"]
                        topics.update({scheduled_plan_topic: scheduled_plan})
                for time_plan_topic, time_play_payload in self.all_received_topics.items():
                    if re.search(f"openWB/vehicle/template/charge_template/{index}"
                                 "/time_charging/plans/[0-9]+$", time_plan_topic) is not None:
                        time_plan = copy.deepcopy(decode_payload(time_play_payload))
                        time_plan["phases_to_use"] = get_new_phases_to_use(
                            "openWB/general/chargemode_config/time_charging/phases_to_use")
                        topics.update({time_plan_topic: time_plan})

                charge_template.pop("et")
                return topics
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(82)

    def upgrade_datastore_83(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/system/device/[0-9]+", topic) is not None:
                payload = decode_payload(payload)
                index = get_index(topic)
                if payload.get("type") == "solaredge":
                    for component_topic, component_payload in self.all_received_topics.items():
                        if re.search(f"openWB/system/device/{index}/component/[0-9]+/config",
                                     component_topic) is not None:
                            config_payload = decode_payload(component_payload)
                            if (config_payload["type"] == "bat" and
                                    config_payload["configuration"].get("battery_index") is None):
                                config_payload["configuration"].update({
                                    "battery_index": 1,
                                })
                                return {component_topic: config_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(83)

    def upgrade_datastore_84(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("^openWB/vehicle/template/charge_template/[0-9]+$", topic) is not None:
                index = get_index(topic)
                template = decode_payload(payload)
                if template.get("id") is None:
                    template["id"] = int(index)
                if template["chargemode"]["scheduled_charging"].get("plans") is None:
                    template["chargemode"]["scheduled_charging"]["plans"] = []
                if template["time_charging"].get("plans") is None:
                    template["time_charging"]["plans"] = []
                for template_topic, template_payload in self.all_received_topics.items():
                    if re.search(f"openWB/vehicle/template/charge_template/{index}/chargemode/scheduled_charging/plans/"
                                 "[0-9]+$", template_topic) is not None:
                        plan = decode_payload(template_payload)
                        if isinstance(plan["frequency"]["once"], List):
                            plan["frequency"]["once"] = plan["frequency"]["once"][0]
                        template["chargemode"]["scheduled_charging"]["plans"].append(plan)
                    elif re.search(f"openWB/vehicle/template/charge_template/{index}/time_charging/plans/"
                                   "[0-9]+$", template_topic) is not None:
                        plan = decode_payload(template_payload)
                        template["time_charging"]["plans"].append(plan)
                return {topic: template}
            elif re.search("^openWB/vehicle/template/ev_template/[0-9]+$", topic) is not None:
                template = decode_payload(payload)
                if template.get("id") is None:
                    template["id"] = int(get_index(topic))
                return {topic: template}
            elif re.search("openWB/chargepoint/template/[0-9]+$", topic) is not None:
                index = get_index(topic)
                template = decode_payload(payload)
                if template["autolock"].get("plans") is None:
                    template["autolock"]["plans"] = []
                if template.get("id") is None:
                    template["id"] = int(index)
                for template_topic, template_payload in self.all_received_topics.items():
                    if re.search("^openWB/chargepoint/template/[0-9]+/autolock/[0-9]+$", template_topic) is not None:
                        plan = decode_payload(template_payload)
                        if plan.get("id") is None:
                            plan["id"] = int(get_second_index(template_topic))
                        template["autolock"]["plans"].append(plan)
                return {topic: template}

        def cp_upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/chargepoint/[0-9]+/config", topic) is not None:
                payload = decode_payload(payload)
                index = get_index(topic)
                if payload["template"] is not None:
                    charge_template = decode_payload(
                        self.all_received_topics[f'openWB/vehicle/template/charge_template/{payload["template"]}'])
                    return {f'openWB/chargepoint/{index}/set/charge_template': charge_template}
        self._loop_all_received_topics(upgrade)
        self._loop_all_received_topics(cp_upgrade)
        self._append_datastore_version(84)

    def upgrade_datastore_85(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/system/device/[0-9]+", topic) is not None:
                payload = decode_payload(payload)
                index = get_index(topic)
                if payload.get("type") == "good_we":
                    for component_topic, component_payload in self.all_received_topics.items():
                        if re.search(f"openWB/system/device/{index}/component/[0-9]+/config",
                                     component_topic) is not None:
                            config_payload = decode_payload(component_payload)
                            if (config_payload["type"] == "bat" and
                                    config_payload["configuration"].get("battery_index") is None):
                                config_payload["configuration"].update({
                                    "battery_index": 1,
                                })
                                return {component_topic: config_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(85)

    def upgrade_datastore_86(self) -> None:
        if "openWB/bat/get/power_limit_controllable" not in self.all_received_topics:
            self.__update_topic("openWB/bat/get/power_limit_controllable", False)
        # 2026-05-06: Topic "openWB/bat/config/bat_control_permitted" wurde später entfernt
        # und wird daher nicht mehr in upgrade_datastore_86 hinzugefügt
        self._append_datastore_version(86)

    def upgrade_datastore_87(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if (re.search("openWB/vehicle/template/charge_template/[0-9]+$", topic) is not None or
                    re.search("openWB/vehicle/template/ev_template/[0-9]+$", topic) is not None):
                payload = decode_payload(payload)
                index = int(get_index(topic))
                payload.update({"id": index})
                return {topic: payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(87)

    def upgrade_datastore_88(self) -> None:
        pub_system_message({}, "Es gibt ein neues Theme: das Koala-Theme! Smarthpone-optimiert und mit "
                           "Energiefluss-Diagramm & Karten-Ansicht der Ladepunkte", MessageType.INFO)
        self._append_datastore_version(88)

    def upgrade_datastore_89(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("^openWB/io/action/[0-9]+/config$", topic) is not None:
                payload = decode_payload(payload)
                # modify key "input_matrix" to "matrix" for all patterns
                if "input_pattern" not in payload["configuration"] and "output_pattern" not in payload["configuration"]:
                    # No input/output patterns found in IO action configuration
                    return None
                log.debug(f"Updating IO action configuration: {topic}: {payload}")
                if "input_pattern" in payload["configuration"]:
                    for pattern in payload["configuration"]["input_pattern"]:
                        if "input_matrix" in pattern:
                            pattern["matrix"] = pattern.pop("input_matrix")
                if "output_pattern" in payload["configuration"]:
                    for pattern in payload["configuration"]["output_pattern"]:
                        if "input_matrix" in pattern:
                            pattern["matrix"] = pattern.pop("input_matrix")
                log.debug(f"Updated IO action configuration: {topic}: {payload}")
                return {topic: payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(89)

    def upgrade_datastore_90(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/chargepoint/[0-9]+/config", topic) is not None:
                config = decode_payload(payload)
                if config["type"] == "external_openwb":
                    log.info(f"Update an LP {config['name']} angestoßen.")
                    ip_address = config["configuration"]["ip_address"]
                    branch = decode_payload(self.all_received_topics[
                        "openWB/system/current_branch"])
                    if branch == "master":
                        tag = "*HEAD*"
                    else:
                        tag = re.search(r"\[([^\]]+)\]",
                                        decode_payload(self.all_received_topics["openWB/system/current_branch_commit"])
                                        ).group(1)
                    pub.pub_single("openWB/set/command/primary/todo",
                                   json.dumps({"command": "systemUpdate",
                                               "data": {"branch": branch,
                                                        "tag": tag, }}),
                                   ip_address,
                                   no_json=True)
                    time.sleep(2)
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(90)

    def upgrade_datastore_91(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/vehicle/template/ev_template/[0-9]+$", topic) is not None:
                payload = decode_payload(payload)
                if "bidi" not in payload:
                    payload.update({"bidi": False})
                return {topic: payload}
            elif re.search("openWB/vehicle/template/charge_template/[0-9]+$", topic) is not None:
                payload = decode_payload(payload)
                for plan in payload["chargemode"]["scheduled_charging"]["plans"]:
                    if "bidi" not in plan:
                        plan.update({"bidi": False, "bidi_power": 10000})
                return {topic: payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(91)

    def upgrade_datastore_92(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/vehicle/template/charge_template/[0-9]+$", topic) is not None:
                payload = decode_payload(payload)
                for plan in payload["chargemode"]["scheduled_charging"]["plans"]:
                    if "bidi" in plan:
                        bidi_charging_enabled = plan["bidi"]
                        plan.pop("bidi")
                        plan.update({"bidi_charging_enabled": bidi_charging_enabled})
                return {topic: payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(92)

    def upgrade_datastore_93(self) -> None:
        # Pläne die keinen plans Key haben, id=None
        max_id = -1
        none_id = False
        modified_topics = {}
        for topic, payload in self.all_received_topics.items():
            if re.search("openWB/vehicle/template/charge_template/[0-9]+$", topic) is not None:
                payload = decode_payload(payload)
                try:
                    for plan in payload["chargemode"]["scheduled_charging"]["plans"]:
                        try:
                            max_id = max(plan["id"], max_id)
                        except TypeError:
                            if plan["id"] is None:
                                none_id = True
                            else:
                                raise TypeError(f"Plan {plan} hat keinen Key 'id' und ist kein NoneType.")
                except KeyError:
                    payload["chargemode"]["scheduled_charging"].update({"plans": []})
                    modified_topics[f"openWB/set/vehicle/template/charge_template/{get_index(topic)}"] = payload
        if none_id:
            for topic, payload in self.all_received_topics.items():
                if re.search("openWB/vehicle/template/charge_template/[0-9]+$", topic) is not None:
                    payload = decode_payload(payload)
                    for plan in payload["chargemode"]["scheduled_charging"]["plans"]:
                        if plan["id"] is None:
                            plan["id"] = max_id + 1
                            max_id += 1
                    modified_topics[f"openWB/vehicle/template/charge_template/{get_index(topic)}"] = payload

        max_id = -1
        none_id = False
        for topic, payload in self.all_received_topics.items():
            if re.search("openWB/vehicle/template/charge_template/[0-9]+$", topic) is not None:
                payload = decode_payload(payload)
                try:
                    for plan in payload["time_charging"]["plans"]:
                        try:
                            max_id = max(plan["id"], max_id)
                        except TypeError:
                            if plan["id"] is None:
                                none_id = True
                            else:
                                raise TypeError(f"Plan {plan} hat keinen Key 'id' und ist kein NoneType.")
                except KeyError:
                    payload["time_charging"].update({"plans": []})
                    modified_topics[f"openWB/vehicle/template/charge_template/{get_index(topic)}"] = payload
        if none_id:
            for topic, payload in self.all_received_topics.items():
                if re.search("openWB/vehicle/template/charge_template/[0-9]+$", topic) is not None:
                    payload = decode_payload(payload)
                    for plan in payload["time_charging"]["plans"]:
                        if plan["id"] is None:
                            plan["id"] = max_id + 1
                            max_id += 1
                    modified_topics[f"openWB/vehicle/template/charge_template/{get_index(topic)}"] = payload

        max_id = -1
        none_id = False
        for topic, payload in self.all_received_topics.items():
            if re.search("openWB/chargepoint/template/[0-9]+$", topic) is not None:
                payload = decode_payload(payload)
                try:
                    for plan in payload["autolock"]["plans"]:
                        try:
                            max_id = max(plan["id"], max_id)
                        except TypeError:
                            if plan["id"] is None:
                                none_id = True
                            else:
                                raise TypeError(f"Plan {plan} hat keinen Key 'id' und ist kein NoneType.")
                except KeyError:
                    payload["autolock"].update({"plans": []})
                    modified_topics[f"openWB/chargepoint/template/{get_index(topic)}"] = payload
        if none_id:
            for topic, payload in self.all_received_topics.items():
                if re.search("openWB/chargepoint/template/[0-9]+$", topic) is not None:
                    payload = decode_payload(payload)
                    for plan in payload["autolock"]["plans"]:
                        if plan["id"] is None:
                            plan["id"] = max_id + 1
                            max_id += 1
                    modified_topics[f"openWB/chargepoint/template/{get_index(topic)}"] = payload
        for topic, payload in modified_topics.items():
            self.__update_topic(topic, payload)
        self._append_datastore_version(93)

    def upgrade_datastore_94(self):
        def upgrade(topic, payload):
            ids = []
            if re.search("openWB/vehicle/template/charge_template/[0-9]+$", topic) is not None:
                payload = decode_payload(payload)
                for plan in payload["chargemode"]["scheduled_charging"]["plans"]:
                    if plan["id"] is not None:
                        ids.append(plan["id"])
                ids.sort()
                unique_ids = set(ids)
                if len(ids) != len(unique_ids):
                    max_id = decode_payload(
                        self.all_received_topics["openWB/command/max_id/charge_template_scheduled_plan"])
                    for plan in payload["chargemode"]["scheduled_charging"]["plans"]:
                        try:
                            unique_ids.remove(plan["id"])
                        except KeyError:
                            max_id += 1
                            plan["id"] = max_id
                    return {topic: payload, "openWB/command/max_id/charge_template_scheduled_plan": max_id}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(94)

    def upgrade_datastore_95(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            # Fix id in charge and ev templates
            if (
                re.search("openWB/vehicle/template/charge_template/[0-9]+$", topic) is not None
                or re.search("openWB/vehicle/template/ev_template/[0-9]+$", topic) is not None
            ):
                payload = decode_payload(payload)
                topic_index = int(get_index(topic))
                if "id" not in payload or payload["id"] != topic_index:
                    log.error(
                        f"Fixing id in template {topic} from {payload.get('id')} to {topic_index}"
                    )
                    payload["id"] = topic_index
                    return {topic: payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(95)

    def upgrade_datastore_96(self) -> None:
        self._append_datastore_version(96)

    def upgrade_datastore_97(self) -> None:
        self._append_datastore_version(97)

    def upgrade_datastore_98(self) -> None:
        version_str = decode_payload(
            self.all_received_topics.get("openWB/system/version", "2.1.9"))
        if '-' in version_str:
            version = version_str.split('-', 1)[0]
        else:
            version = version_str
        major, minor, feature = (int(x) for x in version.split("."))
        if (major, minor, feature) == (2, 1, 8):
            self.__update_topic("openWB/general/temporary_charge_templates_active", True)
        pub_system_message(
            {},
            "Die temporären Ladeeinstellungen können ab jetzt benutzerdefiniert unter Einstellungen -> Allgemein"
            " -> Darstellung & Bedienung angewendet werden.",
            MessageType.INFO,
        )
        self._append_datastore_version(98)

    def upgrade_datastore_99(self) -> None:
        # bei Aktualisierung den max_bat_soc auf min_bat_soc setzen
        # Regelung verhält sich dadurch wie bisher konfiguriert
        # max_bat_soc kann nicht kleiner als min_bat_soc werden
        min_bat_soc = decode_payload(self.all_received_topics[
            "openWB/general/chargemode_config/pv_charging/min_bat_soc"])

        self.__update_topic("openWB/general/chargemode_config/pv_charging/max_bat_soc", min_bat_soc)
        self._append_datastore_version(99)

    def upgrade_datastore_100(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if "openWB/general/chargemode_config/retry_failed_phase_switches" == topic:
                return {"openWB/general/chargemode_config/pv_charging/retry_failed_phase_switches":
                        decode_payload(payload)}
            if "openWB/general/chargemode_config/phase_switch_delay" == topic:
                return {"openWB/general/chargemode_config/pv_charging/phase_switch_delay":
                        decode_payload(payload)}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(100)

    def upgrade_datastore_101(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/system/device/[0-9]+/config$", topic) is not None:
                payload = decode_payload(payload)
                # add phase
                if payload.get("type") == "shelly" and "phase" not in payload["configuration"]:
                    payload["configuration"].update({"phase": 1})
                Pub().pub(topic, payload)
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(101)

    def upgrade_datastore_102(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if "openWB/optional/et/provider" == topic:
                return {"openWB/optional/ep/flexible_tariff/provider": decode_payload(payload)}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(102)

    def upgrade_datastore_103(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/system/device/[0-9]+", topic) is not None:
                payload = decode_payload(payload)
                index = get_index(topic)
                if payload.get("type") == "victron":
                    for component_topic, component_payload in self.all_received_topics.items():
                        if re.search(f"openWB/system/device/{index}/component/[0-9]+/config$",
                                     component_topic) is not None:
                            config_payload = decode_payload(component_payload)
                            if (config_payload["type"] == "bat" and
                                    config_payload["configuration"].get("vebus_id") is None):
                                config_payload["configuration"].update({
                                    "vebus_id": 228,
                                })
                                return {component_topic: config_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(103)

    def upgrade_datastore_104(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if "openWB/optional/ep/flexible_tariff/provider" == topic:
                provider = decode_payload(payload)
                if provider["type"] == "awattar":
                    if provider["configuration"].get("net") is None:
                        provider["configuration"]["net"] = False
                        provider["configuration"]["fix"] = 0.015
                        provider["configuration"]["proportional"] = 0.03
                        provider["configuration"]["tax"] = 0.2
                        return {topic: provider}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(104)

    def upgrade_datastore_105(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if "openWB/general/charge_log_data_config" == topic:
                config = decode_payload(payload)
                if config.get("data_exported_since_mode_switch") is None:
                    config["data_exported_since_mode_switch"] = False
                if config.get("chargepoint_exported_at_start") is None:
                    config["chargepoint_exported_at_start"] = False
                if config.get("chargepoint_exported_at_end") is None:
                    config["chargepoint_exported_at_end"] = False
                return {topic: config}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(105)

    def upgrade_datastore_106(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/vehicle/[0-9]+/soc_module/config", topic) is not None:
                config = decode_payload(payload)
                if config.get("type") == "http" or config.get("type") == "mqtt":
                    config["configuration"]["calculate_soc"] = False
                return {topic: config}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(106)

    def upgrade_datastore_107(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/optional/ep/flexible_tariff/provider", topic) is not None:
                provider = decode_payload(payload)
                if provider.get("type") == "awattar":
                    if provider["configuration"].get("fix") is not None and provider["configuration"]["fix"] > 0.005:
                        # convert fix from ct/kWh to €/kWh
                        provider["configuration"]["fix"] = round(provider["configuration"]["fix"] / 1000.0, 7)
                        return {topic: provider}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(107)

    def upgrade_datastore_108(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/chargepoint/[0-9]+/set/log$", topic) is not None:
                log_data = decode_payload(payload)
                if log_data.get("time_charged") is not None:
                    if isinstance(log_data["time_charged"], str):
                        log_data["time_charged"] = 0
                        return {topic: log_data}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(108)

    def upgrade_datastore_109(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("^openWB/bat/[0-9]+/get/power$", topic) is not None:
                index = get_index(topic)
                new_topics = {}
                # add new topics for battery control:
                # openWB/bat/[0-9]+/get/max_charge_power => 0
                # openWB/bat/[0-9]+/get/max_discharge_power => 0
                if f"openWB/bat/{index}/get/max_charge_power" not in self.all_received_topics:
                    new_topics[f"openWB/bat/{index}/get/max_charge_power"] = 0
                if f"openWB/bat/{index}/get/max_discharge_power" not in self.all_received_topics:
                    new_topics[f"openWB/bat/{index}/get/max_discharge_power"] = 0
                return new_topics if new_topics else None
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(109)

    def upgrade_datastore_110(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/chargepoint/[0-9]+/config", topic) is not None:
                config = decode_payload(payload)
                if config.get("type") == "openwb_dc_adapter":
                    config["configuration"]["user"] = None
                    config["configuration"]["password"] = None
                    ip_address = config["configuration"].pop("ip_address")
                    config["configuration"]["url"] = f'http://{ip_address}/connect.php'
                    return {topic: config}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(110)

    def upgrade_datastore_111(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            # add "userManagementSupported" flag if display theme "cards" is selected
            if re.search("openWB/optional/int_display/theme", topic) is not None:
                configuration_payload = decode_payload(payload)
                configuration_payload.update(
                    {"userManagementSupported": True if configuration_payload.get("type") == "cards" else False})
                return {topic: configuration_payload}
            # add "userManagementSupported" flag if web theme "koala" is selected
            if re.search("openWB/general/web_theme", topic) is not None:
                configuration_payload = decode_payload(payload)
                configuration_payload.update(
                    {"userManagementSupported": True if configuration_payload.get("type") == "koala" else False})
                return {topic: configuration_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(111)

    def upgrade_datastore_112(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/vehicle/[0-9]+/soc_module/config", topic) is not None:
                payload = decode_payload(payload)
                if payload.get("type") == "bmwbc":
                    pub_system_message(
                        {},
                        "Die Schnittstelle des bisherigen BMW-Moduls wurde eingestellt und "
                        "die SoC-Abfrage über die neue Schnittstelle BMW CarData von der Community implementiert. "
                        "Bitte die Kopplung im neuen BMW-Modul durchführen.",
                        MessageType.INFO,
                    )
                    return {topic: NO_MODULE}
        run_command(['pip', 'uninstall', 'bimmer_connected', '-y'], process_exception=True)
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(112)

    def upgrade_datastore_113(self) -> None:
        """
        Migrate old single 'sungrow' devices into new modules:
         - 'sungrow_sg' for SG family (no version field)
         - 'sungrow_sh' for SH family (keeps numeric version 0 or 1)

        Old version mapping:
         * 0 -> sungrow_sh, version 0
         * 1 -> sungrow_sg (remove version)
         * 2 -> sungrow_sg (remove version)
         * 3 -> sungrow_sh, version 1
        Default for missing/unknown old version: sungrow_sg (no version).
        """
        def upgrade(topic: str, payload) -> None:
            if re.search(r"^openWB/system/device/[0-9]+/config$", topic) is not None:
                device = decode_payload(payload)
                if device.get("type") == "sungrow":
                    # inline normalization: handle Version enum, ints, numeric strings
                    old_raw = device.get("configuration", {}).get("version")
                    old_version = None
                    if old_raw is None:
                        old_version = None
                    else:
                        try:
                            # Version enum -> int
                            if isinstance(old_raw, Version):
                                old_version = int(old_raw)
                            else:
                                # numeric-like: int or numeric string
                                old_version = int(old_raw)
                        except Exception:
                            old_version = None

                    new_type = "sungrow_sg"
                    new_version = None

                    if old_version == 0:
                        new_type = "sungrow_sh"
                        new_version = 0
                    elif old_version in (1, 2):
                        new_type = "sungrow_sg"
                        new_version = None
                    elif old_version == 3:
                        new_type = "sungrow_sh"
                        new_version = 1
                    else:
                        new_type = "sungrow_sg"
                        new_version = None

                    changed = False

                    if device.get("type") != new_type:
                        device["type"] = new_type
                        changed = True

                    if "configuration" not in device or device["configuration"] is None:
                        device["configuration"] = {}

                    if new_version is None:
                        if "version" in device["configuration"]:
                            device["configuration"].pop("version", None)
                            changed = True
                    else:
                        if device["configuration"].get("version") != new_version:
                            device["configuration"]["version"] = new_version
                            changed = True

                    if changed:
                        device_name = device.get("name")
                        device_id = device.get("id")
                        log.info(
                            f"Upgrading sungrow device {device_name!r} (id={device_id}) -> "
                            f"type='{new_type}'"
                            + (f", version={new_version}" if new_version is not None else ", no version")
                        )
                        Pub().pub(topic, device)

                        if new_version is not None:
                            try:
                                version_name = Version(new_version).name
                            except Exception:
                                version_name = str(new_version)
                            pub_system_message(
                                device,
                                (f"Die Konfiguration von '{device_name}' wurde aktualisiert. "
                                 f"Bitte in den Geräteeinstellungen sicherstellen, dass Version "
                                 f"'{version_name}' korrekt ist"),
                                MessageType.INFO,
                            )
                        else:
                            pub_system_message(
                                device,
                                (f"Die Sungrow-Geräte-Konfiguration wurde aktualisiert: Gerät "
                                 f"'{device_name}' auf Typ '{new_type}'."),
                                MessageType.INFO,
                            )
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(113)

    def upgrade_datastore_114(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if "openWB/general/charge_log_data_config" == topic:
                config = decode_payload(payload)
                if config.get("vehicle_odometer") is None:
                    config["vehicle_odometer"] = False
                return {topic: config}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(114)

    def upgrade_datastore_115(self) -> None:
        """
        Ensure new backup cloud configuration field `max_backups` is present.

        For older datastores the field may be missing; normalizing to `0`
        guarantees the semantics "0 = keine automatische Löschung" and
        prevents null/undefined being written back from the UI.
        """

        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search(r"^openWB/system/backup_cloud/config$", topic) is None:
                return None

            configuration_payload = decode_payload(payload)
            cloud_type = configuration_payload.get("type")
            if cloud_type not in ("nextcloud", "samba"):
                return None

            configuration_payload.setdefault("configuration", {})
            if configuration_payload["configuration"].get("max_backups") is None:
                configuration_payload["configuration"]["max_backups"] = 0

            return {topic: configuration_payload}

        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(115)

    def upgrade_datastore_116(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/vehicle/[0-9]+/soc_module/config", topic) is not None:
                payload = decode_payload(payload)
                if payload.get("type") == "manual" and payload["configuration"].get("reset_after_unplug") is None:
                    payload["configuration"]["reset_after_unplug"] = False
                    return {topic: payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(116)

    def upgrade_datastore_117(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("^openWB/bat/[0-9]+/get/power$", topic) is not None:
                index = get_index(topic)
                new_topics = {}
                if f"openWB/bat/{index}/config/max_power" not in self.all_received_topics:
                    new_topics[f"openWB/bat/{index}/config/max_power"] = 0
                return new_topics if new_topics else None
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(117)

    def upgrade_datastore_118(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("^openWB/vehicle/[0-9]+/soc_module/config$", topic) is not None:
                configuration_payload = decode_payload(payload)
                if configuration_payload.get("type") == "homeassistant":
                    ha_config = configuration_payload.get("configuration", {})
                    if ha_config.get("entity_id") is not None:
                        ha_config["entity_soc"] = ha_config.pop("entity_id")
                        return {topic: configuration_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(118)

    def upgrade_datastore_119(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/system/device/[0-9]+", topic) is not None:
                payload = decode_payload(payload)
                index = get_index(topic)
                if payload.get("type") == "victron":
                    for component_topic, component_payload in self.all_received_topics.items():
                        if re.search(f"openWB/system/device/{index}/component/[0-9]+/config$",
                                     component_topic) is not None:
                            config_payload = decode_payload(component_payload)
                            if (config_payload["type"] == "bat" and
                                    config_payload["configuration"].get("vebus_id") is not None):
                                config_payload["configuration"].pop("vebus_id", None)
                                return {component_topic: config_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(119)

    def upgrade_datastore_120(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("^openWB/bat/config/power_limit_mode$", topic) is not None:
                mode = decode_payload(payload)
                if mode == "no_limit" or mode == "limit_stop":
                    mode = "mode_no_discharge"
                    return {topic: mode}
                elif mode == "limit_home_consumption":
                    mode = "mode_discharge_home_consumption"
                    return {topic: mode}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(120)

    def upgrade_datastore_121(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search(r"^openWB/bat/[0-9]+/get/max_discharge_power$", topic) is not None:
                payload = decode_payload(payload)
                if isinstance(payload, (int, float)):
                    payload = -abs(payload)
                    return {topic: payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(121)

    def upgrade_datastore_122(self) -> None:
        for folder in ("daily_log", "monthly_log"):
            path_list = Path(Path(__file__).resolve().parents[2]/"data"/folder).glob('**/*.json')
            for path in path_list:
                with open(path, "r+") as jsonFile:
                    try:
                        content = json.load(jsonFile)
                        for entry in content["entries"]:
                            if entry.get("prices") is not None and entry["prices"].get("fault_state") is None:
                                entry["prices"]["fault_state"] = None
                            for cp in entry.get("cp", {}).values():
                                if cp.get("fault_state") is None:
                                    cp["fault_state"] = None
                            for ev_data in entry.get("ev", {}).values():
                                if ev_data.get("fault_state") is None:
                                    ev_data["fault_state"] = None
                            for counter in entry.get("counter", {}).values():
                                if counter.get("fault_state") is None:
                                    counter["fault_state"] = None
                            for pv in entry.get("pv", {}).values():
                                if pv.get("fault_state") is None:
                                    pv["fault_state"] = None
                            for bat in entry.get("bat", {}).values():
                                if bat.get("fault_state") is None:
                                    bat["fault_state"] = None
                            if entry.get("hc") is not None and entry["hc"].get("all") is not None:
                                if entry["hc"]["all"].get("fault_state") is None:
                                    entry["hc"]["all"]["fault_state"] = None

                        jsonFile.seek(0)
                        json.dump(content, jsonFile)
                        jsonFile.truncate()
                        log.debug(f"Format der Logdatei '{path}' aktualisiert.")
                    except FileNotFoundError:
                        pass
                    except Exception:
                        log.exception(f"Logdatei '{path}' konnte nicht konvertiert werden.")
        self._append_datastore_version(122)

    def upgrade_datastore_123(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("^openWB/system/backup_cloud/config$", topic) is not None:
                configuration_payload = decode_payload(payload)
                if (configuration_payload.get("type") == "nextcloud" and
                        configuration_payload["configuration"].get("base_path") is None):
                    configuration_payload["configuration"].update({"base_path": None})
                    return {topic: configuration_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(123)

    def upgrade_datastore_124(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("^openWB/vehicle/[0-9]+/soc_module/config$", topic) is not None:
                configuration_payload = decode_payload(payload)
                if configuration_payload.get("type") == "json":
                    json_config = configuration_payload.get("configuration", {})
                    if "odometer_pattern" not in json_config:
                        json_config["odometer_pattern"] = None
                        return {topic: configuration_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(124)

    def upgrade_datastore_125(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if "openWB/optional/ep/flexible_tariff/provider" == topic:
                provider = decode_payload(payload)
                if provider["type"] == "energycharts":
                    surcharge = provider["configuration"]["surcharge"]
                    if surcharge > 0.1:  # entspricht mehr als 0.1ct/kWh konfiguriertem Zuschlag
                        provider["configuration"]["surcharge"] = surcharge / 100000
                        return {topic: provider}
            if ("openWB/optional/ep/flexible_tariff/provider" == topic or
                    "openWB/optional/ep/grid_fee/provider" == topic):
                provider = decode_payload(payload)
                if provider["type"] == "fixed_hours":
                    changed = False
                    for i, tarif in enumerate(provider["configuration"]["tariffs"]):
                        price = tarif.get("price", 0)
                        if price > 0.001:  # entspricht mehr als 0,1ct/kWh konfiguriertem Tarifpreis
                            provider["configuration"]["tariffs"][i]["price"] = price / 1000
                            changed = True
                    default_price = provider["configuration"].get("default_price", 0)
                    if default_price > 0.001:
                        provider["configuration"]["default_price"] = default_price / 1000
                        changed = True
                    if changed:
                        return {topic: provider}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(125)

    def upgrade_datastore_126(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if "openWB/optional/ep/flexible_tariff/provider" == topic:
                provider = decode_payload(payload)
                if provider.get("type") == "energycharts":
                    changed = False
                    if provider["configuration"].get("net") is None:
                        provider["configuration"]["net"] = True
                        changed = True
                    if provider["configuration"].get("tax") is None:
                        provider["configuration"]["tax"] = 19
                        changed = True
                    if changed:
                        return {topic: provider}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(126)

    def upgrade_datastore_127(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/system/device/[0-9]+", topic) is not None:
                payload = decode_payload(payload)
                index = get_index(topic)
                if payload.get("type") == "sonnenbatterie":
                    for component_topic, component_payload in self.all_received_topics.items():
                        if re.search(f"openWB/system/device/{index}/component/[0-9]+/config$",
                                     component_topic) is not None:
                            config_payload = decode_payload(component_payload)
                            if (config_payload["type"] == "counter_consumption" and
                                    config_payload["configuration"].get("counter_id") is None):
                                config_payload["configuration"].update({
                                    "counter_id": 0,
                                })
                                return {component_topic: config_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(127)

    def upgrade_datastore_128(self) -> None:
        """
        Consolidate 3 separate SMA battery modules (bat, bat_tesvolt, bat_smart_energy)
        into single unified bat module with version field.
        Maps old component types to new versioned structure:
        - bat (with hybrid=True in inverter) -> bat with version:0 (hybrid)
        - bat (with hybrid=False in inverter) -> bat with version:1 (sbs - standalone battery)
        - bat_smart_energy -> bat with version:0 (hybrid)
        - bat_tesvolt -> bat with version:2 (tesvolt)
        """
        upgraded = []

        def upgrade_component(topic: str, payload) -> Optional[dict]:
            if re.search(r"^openWB/system/device/[0-9]+/component/[0-9]+/config$", topic) is not None:
                component = decode_payload(payload)
                device_id = get_index(topic)
                device_topic = f"openWB/system/device/{device_id}/config"
                if device_topic not in self.all_received_topics:
                    return None
                device_config = decode_payload(self.all_received_topics[device_topic])
                if not str(device_config.get("type", "")).startswith("sma_sunny_boy"):
                    return None
                if component.get("type") == "bat_tesvolt":
                    component["type"] = "bat"
                    component["configuration"] = {
                        "version": 2,
                        "modbus_id": 25
                    }
                    upgraded.append(topic)
                    return {topic: component}
                elif component.get("type") == "bat_smart_energy":
                    component["type"] = "bat"
                    old_config = component.get("configuration", {})
                    component["configuration"] = {
                        "version": 0,
                        "modbus_id": old_config.get("modbus_id", 3)
                    }
                    upgraded.append(topic)
                    return {topic: component}
                elif component.get("type") == "bat":
                    is_hybrid = False
                    for t, p in self.all_received_topics.items():
                        if re.search(f"^openWB/system/device/{device_id}/component/[0-9]+/config$", t):
                            comp_check = decode_payload(p)
                            if comp_check.get("type") == "inverter":
                                is_hybrid = comp_check.get("configuration", {}).get("hybrid", False)
                                break
                    old_config = component.get("configuration", {})
                    component["configuration"] = {
                        "version": 0 if is_hybrid else 1,
                        "modbus_id": old_config.get("modbus_id", 3)
                    }
                    upgraded.append(topic)
                    return {topic: component}
            return None

        self._loop_all_received_topics(upgrade_component)

        if upgraded:
            pub_system_message(
                {},
                "Die SMA Speicher-Module wurden erfolgreich zusammengeführt. "
                "Deine bestehenden Einstellungen wurden automatisch übernommen.",
                MessageType.INFO
            )

        self._append_datastore_version(128)

    def upgrade_datastore_129(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if "openWB/optional/ep/flexible_tariff/provider" == topic:
                provider = decode_payload(payload)
                if provider["type"] == "fixed_hours":
                    if provider["configuration"].get("update_hours") is None:
                        provider["configuration"]["update_hours"] = list(range(24))
                        return {topic: provider}
                elif provider["type"] == "ostrom":
                    if provider["configuration"].get("update_hours") is None:
                        provider["configuration"]["update_hours"] = [2, 8, 14, 20]
                        return {topic: provider}
                elif provider["type"] == "tibber":
                    if (provider["configuration"].get("update_hours") is None or
                            provider["configuration"].get("includes_grid_fee") is None):
                        if provider["configuration"].get("update_hours") is None:
                            provider["configuration"]["update_hours"] = [14]
                        if provider["configuration"].get("includes_grid_fee") is None:
                            provider["configuration"]["includes_grid_fee"] = True
                        return {topic: provider}
            return None
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(129)

    def upgrade_datastore_130(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if "openWB/optional/ep/flexible_tariff/provider" == topic:
                provider = decode_payload(payload)
                if provider["type"] == "westfalen_wind" and provider["configuration"].get("update_hours") is None:
                    provider["configuration"]["update_hours"] = [0]
                    return {topic: provider}
            return None
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(130)

    def upgrade_datastore_131(self) -> None:
        def _add_colors_to_log(file):
            colors = {}
            try:
                with open(file, "r+") as jsonFile:
                    content_raw = jsonFile.read()
                    try:
                        content = json.loads(content_raw)
                    except json.JSONDecodeError:
                        log.warning("Skipping invalid log file (JSON decode failed): %s", file)
                        return

                    if "colors" in content:
                        return

                    names = content.get("names", {})
                    if not isinstance(names, dict):
                        log.warning("Skipping log file without valid 'names' mapping: %s", file)
                        return

                    for key in names.keys():
                        if "bat" in key:
                            colors[key] = DEFAULT_COLORS.BATTERY.value
                        elif "counter" in key:
                            colors[key] = DEFAULT_COLORS.COUNTER.value
                        elif "cp" in key:
                            colors[key] = DEFAULT_COLORS.CHARGEPOINT.value
                        elif "ev" in key:
                            colors[key] = DEFAULT_COLORS.VEHICLE.value
                        elif "inverter" in key:
                            colors[key] = DEFAULT_COLORS.INVERTER.value
                        else:
                            colors[key] = DEFAULT_COLORS.UNKNOWN.value

                    content["colors"] = colors
                    jsonFile.seek(0)
                    jsonFile.write(json.dumps(content))
                    jsonFile.truncate()
            except OSError:
                # If the file cannot be opened or written, skip it without aborting the upgrade.
                log.warning("Skipping log file due to I/O error: %s", file)

        def add_colors_to_logs():
            files = glob.glob(str(self.base_path / "data" / "daily_log") + "/*")
            files.extend(glob.glob(str(self.base_path / "data" / "monthly_log") + "/*"))
            files.sort()
            with ProcessPoolExecutor() as executor:
                executor.map(_add_colors_to_log, files)

        def upgrade(topic: str, payload) -> Optional[dict]:
            # add vehicle color to vehicle topics
            if re.search("^openWB/vehicle/[0-9]+/name$", topic) is not None:
                log.debug(f"Received vehicle name topic '{topic}'")
                vehicle_color_topic = topic.replace("/name", "/color")
                log.debug(f"Checking for vehicle color topic '{vehicle_color_topic}'")
                if vehicle_color_topic not in self.all_received_topics:
                    log.debug(f"Adding vehicle color topic '{vehicle_color_topic}'"
                              f" with value: '{DEFAULT_COLORS.VEHICLE.value}'")
                    return {vehicle_color_topic: DEFAULT_COLORS.VEHICLE.value}
            # add property "color" to charge points
            if re.search("^openWB/chargepoint/[0-9]+/config$", topic) is not None:
                config = decode_payload(payload)
                log.debug(f"Received charge point config topic '{topic}' with payload: {payload}")
                if "color" not in config:
                    config.update({"color": DEFAULT_COLORS.CHARGEPOINT.value})
                    log.debug(f"Added color to charge point config: {config}")
                    return {topic: config}
            # add property "color" to components
            if re.search("^openWB/system/device/[0-9]+/component/[0-9]+/config$", topic) is not None:
                config = decode_payload(payload)
                log.debug(f"Received component config topic '{topic}' with payload: {payload}")
                if "color" not in config:
                    component_type = (config.get("type") or "").lower()
                    if "counter" in component_type:
                        config.update({"color": DEFAULT_COLORS.COUNTER.value})
                    elif "bat" in component_type:
                        config.update({"color": DEFAULT_COLORS.BATTERY.value})
                    elif "inverter" in component_type:
                        config.update({"color": DEFAULT_COLORS.INVERTER.value})
                    else:
                        log.warning(f"Unknown component type '{config.get('type')}' for topic '{topic}'.")
                        config.update({"color": DEFAULT_COLORS.UNKNOWN.value})
                    log.debug(f"Updated component config with color: {config}")
                    return {topic: config}
        self._loop_all_received_topics(upgrade)
        add_colors_to_logs()
        self._append_datastore_version(131)

    def upgrade_datastore_132(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/vehicle/template/charge_template/[0-9]+$", topic) is not None:
                payload = decode_payload(payload)
                for plan in payload["time_charging"]["plans"]:
                    if plan.get("min_bat_soc") is None:
                        plan.update({"min_bat_soc": None})
                return {topic: payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(132)

    def upgrade_datastore_133(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if ("openWB/optional/ep/flexible_tariff/provider" == topic or
                    "openWB/optional/ep/grid_fee/provider" == topic):
                provider = decode_payload(payload)
                if provider["type"] == "fixed_hours":
                    if provider["configuration"]:
                        if provider["configuration"]["tariffs"]:
                            for tariff in provider["configuration"]["tariffs"] or []:
                                if tariff.get("weekdays") is None:
                                    tariff["weekdays"] = list(range(7))
                            return {topic: provider}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(133)

    def upgrade_datastore_134(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/io/action/[0-9]+/config", topic) is not None:
                config = decode_payload(payload)
                if config.get("type") == "stepwise_control":
                    if config["configuration"]["passthrough_enabled"] is True:
                        if config["configuration"].get("io_output_device") is None:
                            config["configuration"]["io_output_device"] = config["configuration"].get("io_device")
                    else:
                        config["configuration"]["io_output_device"] = None
                    return {topic: config}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(134)

    def upgrade_datastore_135(self) -> None:
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/vehicle/[0-9]+/soc_module/config", topic) is not None:
                configuration_payload = decode_payload(payload)
                # replace cupra,skoda,vwid by vweuda
                if configuration_payload.get("type") in ["cupra", "skoda", "vwid"]:
                    configuration_payload.update({"type": "vweuda"})
                    if configuration_payload['configuration'].get('refreshToken'):
                        configuration_payload['configuration'].pop('refreshToken')
                return {topic: configuration_payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(135)

    def upgrade_datastore_136(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("^openWB/system/device/[0-9]+/config$", topic) is not None:
                payload_device = decode_payload(payload)
                if payload_device.get("type") == "json":
                    index = get_index(topic)
                    modified_topics = {}
                    for topic_component, payload_component in self.all_received_topics.items():
                        if re.search(f"^openWB/system/device/{index}/component/[0-9]+/config$",
                                     topic_component) is not None:
                            payload_component = decode_payload(payload_component)
                            if (
                                payload_component["type"] == "counter" and
                                "jq_frequency" not in payload_component["configuration"]
                            ):
                                payload_component["configuration"].update({"jq_frequency": None})
                                modified_topics[topic_component] = payload_component
                    return modified_topics
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(136)

    def upgrade_datastore_137(self) -> None:
        # Update all counters with new Parameter and default wert
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("openWB/vehicle/template/ev_template/[0-9]+$", topic) is not None:
                payload = decode_payload(payload)
                if "control_pilot_interruption_retry_interval" not in payload:
                    payload["control_pilot_interruption_retry_interval"] = \
                        EvTemplateData().control_pilot_interruption_retry_interval
                    return {topic: payload}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(137)

    def upgrade_datastore_138(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("^openWB/system/device/[0-9]+/config$", topic) is not None:
                payload_device = decode_payload(payload)
                if payload_device.get("type") == "anker_solix":
                    index = get_index(topic)
                    modbus_id = None
                    for topic_component, payload_component in self.all_received_topics.items():
                        if re.search(f"^openWB/system/device/{index}/component/[0-9]+/config$",
                                     topic_component) is not None:
                            payload_component = decode_payload(payload_component)
                            component_modbus_id = payload_component.get("configuration", {}).get("modbus_id")
                            if component_modbus_id is not None:
                                modbus_id = component_modbus_id
                                break
                    payload_device["type"] = "solarbank_max_ac"
                    if modbus_id is not None:
                        payload_device["configuration"]["modbus_id"] = modbus_id
                    return {topic: payload_device}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(138)

    def upgrade_datastore_139(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("^openWB/system/device/[0-9]+/config$", topic) is not None:
                payload_device = decode_payload(payload)
                if payload_device.get("type") in ("solarbank_4_e5000", "solarbank_max_ac"):
                    old_type = payload_device["type"]
                    payload_device["type"] = "solarbank"
                    if old_type == "solarbank_max_ac":
                        index = get_index(topic)
                        for topic_component, payload_component in self.all_received_topics.items():
                            if re.search(f"^openWB/system/device/{index}/component/[0-9]+/config$",
                                         topic_component) is not None:
                                payload_component = decode_payload(payload_component)
                                if payload_component.get("type") == ComponentType.COUNTER.value:
                                    pub_system_message(
                                        payload_device,
                                        "Die Solarbank Max AC unterstuetzt den Zaehler nicht mehr als eigene "
                                        "Komponente. Bitte lege den Anker SOLIX Smart Meter Gen 2 als "
                                        "eigenstaendiges Geraet mit eigener IP-Adresse an und entferne die "
                                        "bisherige Zaehler-Komponente unter Einstellungen -> Konfiguration -> "
                                        "Geraete manuell.", MessageType.WARNING)
                                    break
                    return {topic: payload_device}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(139)

    def upgrade_datastore_140(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            # Add the Sankey diagram to the koala carousel order so it also appears for existing
            # installations.
            if topic == "openWB/general/web_theme":
                configuration_payload = decode_payload(payload)
                if configuration_payload.get("type") == "koala":
                    configuration = configuration_payload.setdefault("configuration", {})
                    slide_order = configuration.get("top_carousel_slide_order")
                    if not isinstance(slide_order, list):
                        slide_order = [
                            "flow_diagram",
                            "history_chart",
                            "daily_totals",
                            "sankey_chart",
                        ]
                    elif "sankey_chart" not in slide_order:
                        slide_order.append("sankey_chart")
                    else:
                        return None
                    configuration["top_carousel_slide_order"] = slide_order
                    return {topic: configuration_payload}
            return None
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(140)

    def upgrade_datastore_141(self) -> None:
        feed_in_limit = False
        for topic, payload in self.all_received_topics.items():
            if re.search("^openWB/vehicle/template/charge_template/[0-9]+$", topic) is not None:
                config = decode_payload(payload)
                pv_config = config.get("chargemode", {}).get("pv_charging", {})
                if "feed_in_limit" in pv_config:
                    feed_in_limit = feed_in_limit or pv_config.pop("feed_in_limit") is True
                    self.__update_topic(topic, config)
        self.__update_topic("openWB/general/chargemode_config/surplus/feed_in_limit", feed_in_limit)

        def move_topic(new_topic: str, old_topic: str) -> None:
            if old_topic in self.all_received_topics:
                payload = decode_payload(self.all_received_topics[old_topic])
                self.__update_topic(new_topic, payload)
                self.__update_topic(old_topic, "")
                log.debug(f"Moved topic '{old_topic}' to '{new_topic}' with value: {payload}")

        chargemode_config_prefix = "openWB/general/chargemode_config"
        old_prefix = "openWB/general/chargemode_config/pv_charging"
        move_topic(f"{chargemode_config_prefix}/bat/mode", f"{old_prefix}/bat_mode")
        move_topic(f"{chargemode_config_prefix}/surplus/feed_in_yield", f"{old_prefix}/feed_in_yield")
        move_topic(f"{chargemode_config_prefix}/surplus/vehicle/switch_on_threshold",
                   f"{old_prefix}/switch_on_threshold")
        move_topic(f"{chargemode_config_prefix}/surplus/vehicle/switch_on_delay", f"{old_prefix}/switch_on_delay")
        move_topic(f"{chargemode_config_prefix}/surplus/vehicle/switch_off_threshold",
                   f"{old_prefix}/switch_off_threshold")
        move_topic(f"{chargemode_config_prefix}/surplus/vehicle/switch_off_delay", f"{old_prefix}/switch_off_delay")
        move_topic(f"{chargemode_config_prefix}/surplus/vehicle/phase_switch_delay", f"{old_prefix}/phase_switch_delay")
        move_topic(f"{chargemode_config_prefix}/surplus/control_range", f"{old_prefix}/control_range")
        move_topic(f"{chargemode_config_prefix}/bat/min_soc", f"{old_prefix}/min_bat_soc")
        move_topic(f"{chargemode_config_prefix}/bat/max_soc", f"{old_prefix}/max_bat_soc")
        move_topic(f"{chargemode_config_prefix}/bat/power_discharge", f"{old_prefix}/bat_power_discharge")
        move_topic(f"{chargemode_config_prefix}/bat/power_discharge_active", f"{old_prefix}/bat_power_discharge_active")
        move_topic(f"{chargemode_config_prefix}/bat/power_reserve", f"{old_prefix}/bat_power_reserve")
        move_topic(f"{chargemode_config_prefix}/bat/power_reserve_active", f"{old_prefix}/bat_power_reserve_active")
        move_topic(f"{chargemode_config_prefix}/surplus/vehicle/retry_failed_phase_switches",
                   f"{old_prefix}/retry_failed_phase_switches")
        self._append_datastore_version(141)

    def upgrade_datastore_142(self) -> None:
        CHARGEMODES = ((Chargemode.SCHEDULED_CHARGING.value, True),
                       (Chargemode.SCHEDULED_CHARGING.value, False),
                       (Chargemode.INSTANT_CHARGING.value, True),
                       (Chargemode.INSTANT_CHARGING.value, False),
                       (Chargemode.ECO_CHARGING.value, True),
                       (Chargemode.ECO_CHARGING.value, False),
                       (Chargemode.PV_CHARGING.value, True),
                       (Chargemode.PV_CHARGING.value, False),
                       (Chargemode.STOP.value, True),
                       (Chargemode.STOP.value, False),)

        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/vehicle/[0-9]+/charge_template", topic) is not None:
                charge_template_id = decode_payload(payload)
                charge_template = decode_payload(
                    self.all_received_topics[f"openWB/vehicle/template/charge_template/{charge_template_id}"])
                if charge_template["chargemode"]["selected"] == chargemode and charge_template["prio"] == prio:
                    grouped_vehicles.append({"type": "vehicle", "id": int(get_index(topic))})

        loadmanagement_prios = []
        for chargemode, prio in CHARGEMODES:
            grouped_vehicles = []
            self._loop_all_received_topics(upgrade)
            if len(grouped_vehicles) == 1:
                loadmanagement_prios.append(grouped_vehicles[0])
            elif len(grouped_vehicles) > 1:
                loadmanagement_prios.append({"type": "group", "children": grouped_vehicles})
        self.__update_topic("openWB/counter/get/loadmanagement_prios", loadmanagement_prios)
        self._append_datastore_version(142)

    def upgrade_datastore_143(self) -> None:
        def add_consumer_dict(file: str) -> None:
            try:
                with open(file, "r+") as jsonFile:
                    content_raw = jsonFile.read()
                    try:
                        content = json.loads(content_raw)
                    except json.JSONDecodeError:
                        log.warning(f"Skipping invalid log file (JSON decode failed): {file}")
                        return

                    entries = content.get("entries")
                    if not isinstance(entries, list):
                        log.warning(f"Skipping log file without valid 'entries' list: {file}")
                        return

                    for entry in entries:
                        if isinstance(entry, dict) and "consumer" not in entry:
                            entry.update({"consumer": {}})

                    jsonFile.seek(0)
                    jsonFile.write(json.dumps(content))
                    jsonFile.truncate()
                    log.debug(f"Updated log file with consumer dict: {file}")
            except OSError:
                log.warning(f"Skipping log file due to I/O error: {file}")
            except Exception:
                log.exception(f"Skipping log file due to unexpected error: {file}")

        files = glob.glob(str(self.base_path / "data" / "daily_log") + "/*")
        files.extend(glob.glob(str(self.base_path / "data" / "monthly_log") + "/*"))
        files.sort()
        with ThreadPoolExecutor() as executor:
            executor.map(add_consumer_dict, files)
        self._append_datastore_version(143)

    def upgrade_datastore_144(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("^openWB/system/device/[0-9]+/config$", topic) is not None:
                payload_device = decode_payload(payload)
                if payload_device.get("type") == "growatt" and \
                   payload_device.get("configuration", {}).get("version") == "MAX":
                    payload_device["configuration"]["version"] = "SPH"
                    pub_system_message(
                        payload_device,
                        "Die Growatt-Geräte-Konfiguration wurde aktualisiert: 'MAX Series' hieß "
                        "in Wirklichkeit 'SPH/SPA Hybrid mit Speicher' und wurde entsprechend "
                        "umbenannt. Außerdem wurde ein Vorzeichenfehler bei der Speicherleistung "
                        "korrigiert - Laden/Entladen wurden bisher vertauscht angezeigt.",
                        MessageType.WARNING)
                    return {topic: payload_device}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(144)

    def upgrade_datastore_145(self) -> None:
        def get_direct_child_counter_ids(hierarchy, parent_counter_id: int) -> List[int]:
            def find_counter_entry(elements) -> Optional[dict]:
                for element in elements:
                    if element.get("type") == "counter" and element.get("id") == parent_counter_id:
                        return element
                    found = find_counter_entry(element.get("children", []))
                    if found is not None:
                        return found
                return None

            parent_entry = find_counter_entry(hierarchy)
            if parent_entry is None:
                return []
            return [
                child["id"]
                for child in parent_entry.get("children", [])
                if child.get("type") == "counter"
            ]

        def upgrade(topic: str, payload) -> Optional[dict]:

            if re.search("openWB/counter/[0-9]+/config", topic) is not None:
                index = get_index(topic)
                new_topics = {}
                if f"openWB/counter/{index}/config/is_home_consumption_counter" not in self.all_received_topics:
                    new_topics[f"openWB/counter/{index}/config/is_home_consumption_counter"] = (
                        get_counter_default_config()["is_home_consumption_counter"]
                    )
                return new_topics if new_topics else None
        self._loop_all_received_topics(upgrade)
        # Remove old Topic
        old_topic = "openWB/counter/config/home_consumption_source_id"
        if old_topic in self.all_received_topics:
            source_id = decode_payload(self.all_received_topics[old_topic])
            hierarchy_topic = "openWB/counter/get/hierarchy"
            hierarchy = decode_payload(self.all_received_topics.get(hierarchy_topic, []))

            if source_id is None:
                # Altes Default-Verhalten beibehalten: Bei None den EVU-Zähler (hierarchy[0]) verwenden.
                if (
                    isinstance(hierarchy, list)
                    and len(hierarchy) > 0
                    and hierarchy[0].get("type") == "counter"
                ):
                    source_id = hierarchy[0].get("id")
                else:
                    log.warning(
                        "Migration der Hausverbrauchs-Zaehler (upgrade_datastore_138) fehlgeschlagen: "
                        f"'{old_topic}' ist None und '{hierarchy_topic}' enthaelt keinen gueltigen EVU-Zaehler."
                    )

            if source_id is not None:
                try:
                    source_id = int(source_id)
                except (TypeError, ValueError):
                    log.warning(f"Invalid '{old_topic}' value: {source_id!r}; skipping migration")
                else:
                    # Bisherigen Source-Counter explizit als Hausverbrauchs-Zähler setzen.
                    self.__update_topic(
                        f"openWB/counter/{source_id}/config/is_home_consumption_counter",
                        CounterMode.HOME_CONSUMPTION.value)

                    # Direkte Kind-Zähler explizit deaktivieren, damit Auto-Vererbung hier endet.
                    if isinstance(hierarchy, list):
                        for child_counter_id in get_direct_child_counter_ids(hierarchy, source_id):
                            self.__update_topic(
                                f"openWB/counter/{child_counter_id}/config/is_home_consumption_counter",
                                CounterMode.NOT_HOME_CONSUMPTION.value)

                    else:
                        log.warning(
                            "Migration der Hausverbrauchs-Zaehler (upgrade_datastore_138) fehlgeschlagen: "
                            f"ungueltige Hierarchie in '{hierarchy_topic}'. "
                            "Direkte Kind-Zaehler des bisherigen Hausverbrauchs-Zaehlers wurden nicht angepasst."
                        )
        self._append_datastore_version(145)

    def upgrade_datastore_146(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search(r"^openWB/consumer/[0-9]+/config$", topic) is not None:
                config_payload = decode_payload(payload)
                if (
                    isinstance(config_payload, dict)
                    and "is_home_consumption_consumer" not in config_payload
                ):
                    updated_payload = config_payload
                    updated_payload["is_home_consumption_consumer"] = CounterMode.AUTO_HOME_CONSUMPTION.value
                    return {topic: updated_payload}
            return None

        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(146)

    def upgrade_datastore_147(self) -> None:
        """Fronius-Modul aufgeräumt: in fronius_http_api umbenannt, sekundären Wechselrichter in den
        Wechselrichter und S0-/SmartMeter-Zähler in einen gemeinsamen Zähler-Typ zusammengeführt."""
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("^openWB/system/device/[0-9]+/config$", topic) is not None:
                payload_device = decode_payload(payload)
                if payload_device.get("type") == "fronius":
                    payload_device["type"] = "fronius_http_api"
                    return {topic: payload_device}
            elif re.search("^openWB/system/device/[0-9]+/component/[0-9]+/config$", topic) is not None:
                payload_component = decode_payload(payload)
                comp_type = payload_component.get("type")
                if comp_type == "inverter_secondary":
                    secondary_id = payload_component.get("configuration", {}).get("id", 1)
                    payload_component["type"] = "inverter"
                    payload_component["configuration"] = {"secondary_id": secondary_id}
                    return {topic: payload_component}
                elif comp_type == "counter_s0":
                    # 3 == COUNTER_VARIANT_S0 in modules.devices.fronius.fronius_http_api.config
                    payload_component["type"] = "counter"
                    payload_component["configuration"] = {"variant": 3, "meter_id": 0}
                    return {topic: payload_component}
                elif comp_type == "counter_sm":
                    payload_component["type"] = "counter"
                    return {topic: payload_component}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(147)

    def upgrade_datastore_148(self) -> None:
        """PSA-Modul entfernt: Die Schnittstelle wurde von PSA/Stellantis bereits 2024 abgeschaltet,
        das Modul lieferte seitdem nur noch eine Fehlermeldung statt eines SoC-Werts."""
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("^openWB/vehicle/[0-9]+/soc_module/config$", topic) is not None:
                payload = decode_payload(payload)
                if payload.get("type") == "psa":
                    pub_system_message(
                        {},
                        "Das PSA-Fahrzeug-Modul wurde entfernt, da PSA/Stellantis die Schnittstelle bereits "
                        "2024 abgeschaltet hat. Bitte konfiguriere ein anderes Fahrzeug-Modul, z.B. Tronity.",
                        MessageType.WARNING,
                    )
                    return {topic: NO_MODULE}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(148)

    def upgrade_datastore_149(self) -> None:
        """Verbraucher ohne Lastmanagement aus der Prioritätensteuerung entfernen."""
        not_controlled_usage_types = {usage_type.value for usage_type in NOT_CONTROLLED}
        not_controlled_consumers = {
            int(get_index(topic))
            for topic, payload in self.all_received_topics.items()
            if re.search(r"^openWB/consumer/[0-9]+/usage$", topic) is not None
            and decode_payload(payload).get("type") in not_controlled_usage_types
        }

        def remove_not_controlled_consumers(entries: list) -> None:
            for entry in entries.copy():
                if entry.get("type") == "consumer" and entry.get("id") in not_controlled_consumers:
                    entries.remove(entry)
                elif entry.get("type") == "group":
                    children = entry.get("children", [])
                    had_children = bool(children)
                    remove_not_controlled_consumers(children)
                    if had_children and not children:
                        entries.remove(entry)

        topic = "openWB/counter/get/loadmanagement_prios"
        if topic in self.all_received_topics:
            loadmanagement_prios = decode_payload(self.all_received_topics[topic])
            migrated_loadmanagement_prios = copy.deepcopy(loadmanagement_prios)
            remove_not_controlled_consumers(migrated_loadmanagement_prios)
            if migrated_loadmanagement_prios != loadmanagement_prios:
                self.__update_topic(topic, migrated_loadmanagement_prios)
        self._append_datastore_version(149)

    def upgrade_datastore_150(self) -> None:
        """Fixed-Hours-Wochentage vom alten Schema (So=0..Sa=6) auf Python weekday() (Mo=0..So=6) migrieren."""

        def _shift_weekday(weekday: int) -> int:
            return (weekday + 6) % 7

        def upgrade(topic: str, payload) -> Optional[dict]:
            if ("openWB/optional/ep/flexible_tariff/provider" == topic or
                    "openWB/optional/ep/grid_fee/provider" == topic):
                provider = decode_payload(payload)
                if provider.get("type") != "fixed_hours":
                    return None
                config = provider.get("configuration", {})
                tariffs = config.get("tariffs", [])
                changed = False
                for tariff in tariffs:
                    active_times = tariff.get("active_times", {})
                    weekdays = active_times.get("weekdays")
                    if isinstance(weekdays, list):
                        converted = []
                        for weekday in weekdays:
                            try:
                                weekday_int = int(weekday)
                            except (TypeError, ValueError):
                                converted.append(weekday)
                                continue
                            converted.append(_shift_weekday(weekday_int))
                        if converted != weekdays:
                            active_times["weekdays"] = converted
                            changed = True
                if changed:
                    return {topic: provider}
            return None

        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(150)

    def upgrade_datastore_151(self):
        """Bereits verknüpfte Verbraucher-Zähler aus der Hierarchie entfernen."""
        hierarchy_topic = "openWB/counter/get/hierarchy"
        hierarchy = decode_payload(self.all_received_topics.get(hierarchy_topic))
        if not isinstance(hierarchy, list) or not hierarchy:
            self._append_datastore_version(151)
            return

        linked_counter_ids = {
            int(extra_meter_id)
            for topic, payload in self.all_received_topics.items()
            if re.search(r"^openWB/consumer/[0-9]+/extra_meter$", topic) is not None
            for extra_meter_id in [decode_payload(payload)]
            if extra_meter_id is not None
        }

        if not linked_counter_ids:
            self._append_datastore_version(151)
            return

        migrated_hierarchy = copy.deepcopy(hierarchy)
        _counter_all = counter_all.CounterAll()
        _counter_all.data.get.hierarchy = migrated_hierarchy
        hierarchy_changed = False

        for linked_counter_id in linked_counter_ids:
            counter_entry = _counter_all.get_entry_of_element(linked_counter_id)
            if not counter_entry or counter_entry.get("type") != ComponentType.COUNTER.value:
                continue
            parent_entry = _counter_all.get_entry_of_parent(linked_counter_id)
            if not parent_entry or parent_entry.get("type") != ComponentType.COUNTER.value:
                continue
            _counter_all.hierarchy_remove_item(linked_counter_id)
            hierarchy_changed = True

        if hierarchy_changed:
            self.__update_topic(hierarchy_topic, _counter_all.data.get.hierarchy)

        self._append_datastore_version(151)

    def upgrade_datastore_152(self):
        user_management_active = decode_payload(
            self.all_received_topics.get("openWB/system/security/user_management_active")
        )
        if user_management_active is True:
            for topic, payload in self.all_received_topics.items():
                match = re.search(r"^openWB/consumer/(\d+)/module$", topic)
                if match is None:
                    continue
                consumer_id = int(match.group(1))
                consumer_module = decode_payload(payload)
                consumer_type = consumer_module.get("type") if isinstance(consumer_module, dict) else None

                add_acl_role("consumer-<id>-access", consumer_id)
                if consumer_type == "mqtt":
                    add_acl_role("consumer-<id>-write-access", consumer_id)
                else:
                    remove_acl_role("consumer-<id>-write-access", consumer_id)
        self._append_datastore_version(152)

    def upgrade_datastore_153(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search(r"^openWB/consumer/[0-9]+/usage$", topic) is not None:
                usage = decode_payload(payload)
                reset_chargemode = usage["reset_chargemode"]
                if reset_chargemode.get("mode") is not None:
                    legacy_target_chargemode = reset_chargemode.get("chargemode", Chargemode.INSTANT_CHARGING)
                    # altes Schema
                    if reset_chargemode["mode"] == "never":
                        reset_chargemode = ResetChargemode(active=False, chargemode=legacy_target_chargemode)
                    elif reset_chargemode["mode"] == "midnight":
                        reset_chargemode = ResetChargemode(active=True, time="00:00",
                                                           frequency=FrequencyDate(selected="daily"),
                                                           chargemode=legacy_target_chargemode)
                    elif reset_chargemode["mode"] == "time":
                        timestamp = reset_chargemode["time"]
                        if timestamp is not None:
                            date = datetime.datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d")
                            time = datetime.datetime.fromtimestamp(timestamp).strftime("%H:%M")
                        else:
                            date = datetime.datetime.today().strftime("%Y-%m-%d")
                            time = "07:00"
                        reset_chargemode = ResetChargemode(
                            active=True, time=time, frequency=FrequencyDate(selected="once", once=date),
                            chargemode=legacy_target_chargemode)

                    usage["reset_chargemode"] = reset_chargemode
                    return {topic: asdict(usage)}
            return None
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(153)

    def upgrade_datastore_154(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search(r"^openWB/consumer/[0-9]+/config$", topic) is not None:
                config = decode_payload(payload)
                if "min_current" in config:
                    if "min_power" not in config:
                        phases = config.get("connected_phases") or 1
                        config["min_power"] = float(config["min_current"]) * phases * 230
                    del config["min_current"]
                    return {topic: config}
            return None

        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(154)

    def upgrade_datastore_155(self) -> None:
        """Veraltete Prioritätsfelder auch aus bereits migrierten Konfigurationen entfernen."""
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.fullmatch(r"openWB/vehicle/template/charge_template/[0-9]+", topic):
                field = "prio"
            elif re.fullmatch(r"openWB/chargepoint/[0-9]+/get/connected_vehicle/config", topic):
                field = "priority"
            else:
                return None
            config = decode_payload(payload)
            if field in config:
                del config[field]
                return {topic: config}
            return None

        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(155)

    def upgrade_datastore_156(self) -> None:
        """Optionale Preisobergrenze für Energy-Charts ergänzen."""
        def upgrade(topic: str, payload) -> Optional[dict]:
            if topic == "openWB/optional/ep/flexible_tariff/provider":
                provider = decode_payload(payload)
                if provider.get("type") == "energycharts":
                    config = provider["configuration"]
                    if "price_cap" not in config:
                        config["price_cap"] = None
                        return {topic: provider}
            return None

        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(156)

    def upgrade_datastore_157(self) -> None:
        """upgrade_datastore_133 hat die Wochentage der Festen Tarifstunden neben active_times statt darin angelegt,
        ausgewertet wird active_times["weekdays"] (KeyError 'weekdays').
        Bereits migrierte Konfigurationen reparieren."""
        def upgrade(topic: str, payload) -> Optional[dict]:
            if ("openWB/optional/ep/flexible_tariff/provider" == topic or
                    "openWB/optional/ep/grid_fee/provider" == topic):
                provider = decode_payload(payload)
                if provider.get("type") != "fixed_hours":
                    return None
                changed = False
                for tariff in (provider.get("configuration") or {}).get("tariffs") or []:
                    if tariff.pop("weekdays", None) is not None:
                        changed = True
                    active_times = tariff.get("active_times")
                    if isinstance(active_times, dict) and active_times.get("weekdays") is None:
                        # ohne Wochentage galt der Zeitraum an allen Tagen, so legt es auch upgrade_datastore_133 an
                        active_times["weekdays"] = list(range(7))
                        changed = True
                if changed:
                    return {topic: provider}
            return None

        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(157)

    def upgrade_datastore_158(self) -> None:
        """E3DC: Speicher-Konfiguration um die für die aktive Speichersteuerung per RSCP nötigen
        Zugangsdaten ergänzen (portal_username/portal_password/rscp_key), falls noch nicht vorhanden."""
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.search("^openWB/system/device/[0-9]+/config$", topic) is not None:
                payload_device = decode_payload(payload)
                if payload_device["type"] == "e3dc":
                    index = get_index(topic)
                    modified_topics = {}
                    for topic_component, payload_component in self.all_received_topics.items():
                        if re.search(f"^openWB/system/device/{index}/component/[0-9]+/config$",
                                     topic_component) is not None:
                            payload_component = decode_payload(payload_component)
                            if payload_component["type"] == "bat":
                                config = payload_component["configuration"]
                                changed = False
                                for key in ("portal_username", "portal_password", "rscp_key"):
                                    if key not in config:
                                        config[key] = None
                                        changed = True
                                if changed:
                                    modified_topics[topic_component] = payload_component
                    return modified_topics
            return None

        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(158)

    def upgrade_datastore_159(self) -> None:
        """Vorgabe des pvnode-Teams: Schreibweise des Anbieternamens vereinheitlicht."""
        def upgrade(topic: str, payload) -> Optional[dict]:
            if topic == "openWB/optional/forecast/provider":
                provider = decode_payload(payload)
                if (isinstance(provider, dict) and provider.get("type") == "pvnode"
                        and provider.get("name") == "PVNode V2"):
                    provider["name"] = "pvnode V2"
                    return {topic: provider}
            return None

        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(159)

    def upgrade_datastore_160(self) -> None:
        """Solax Speicher: Einstellung battery_index (Nummer der Batterie, Standard 1) ergänzen."""
        def upgrade(topic: str, payload) -> Optional[dict]:
            match = re.fullmatch(r"openWB/system/device/([0-9]+)/component/[0-9]+/config", topic)
            if match is None:
                return None
            device_topic = f"openWB/system/device/{match.group(1)}/config"
            device_config = decode_payload(self.all_received_topics.get(device_topic))
            if not isinstance(device_config, dict) or device_config.get("type") != "solax":
                return None
            component_config = decode_payload(payload)
            if component_config.get("type") != "bat" or "battery_index" in component_config["configuration"]:
                return None
            component_config["configuration"]["battery_index"] = 1
            return {topic: component_config}

        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(160)

    def upgrade_datastore_161(self) -> None:
        """Fronius SunSpec Speicher: mppt_index in mppt_index_charge/mppt_index_discharge aufgeteilt."""
        def upgrade(topic: str, payload) -> Optional[dict]:
            match = re.fullmatch(r"openWB/system/device/([0-9]+)/component/[0-9]+/config", topic)
            if match is None:
                return None
            device_topic = f"openWB/system/device/{match.group(1)}/config"
            device_config = decode_payload(self.all_received_topics.get(device_topic))
            if not isinstance(device_config, dict) or device_config.get("type") != "fronius_sunspec":
                return None
            config = decode_payload(payload)
            if config.get("type") != "bat":
                return None
            configuration = config["configuration"]
            if "mppt_index_charge" in configuration or "mppt_index_discharge" in configuration:
                return None
            mppt_index = configuration.pop("mppt_index", None)
            configuration["mppt_index_charge"] = mppt_index if mppt_index is not None else 3
            configuration["mppt_index_discharge"] = 4
            return {topic: config}

        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(161)

    def upgrade_datastore_162(self) -> None:
        """MySkoda: calculate_soc ergänzen, falls noch nicht vorhanden (neue Option zum manuellen
        Erzwingen der SoC-Berechnung während der Ladung, Default False wie das bisherige Verhalten)."""
        def upgrade(topic: str, payload) -> None:
            if re.search("openWB/vehicle/[0-9]+/soc_module/config", topic) is not None:
                config = decode_payload(payload)
                if config.get("type") == "myskoda" and config["configuration"].get("calculate_soc") is None:
                    config["configuration"]["calculate_soc"] = False
                    return {topic: config}
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(162)

    def upgrade_datastore_163(self) -> None:
        """Voltego hat den Betrieb eingestellt, das Modul wurde entfernt. Ein konfigurierter Voltego-Tarif wird
        zurückgesetzt, der Benutzer wird informiert."""
        removed = []

        def upgrade(topic: str, payload) -> Optional[dict]:
            if "openWB/optional/ep/flexible_tariff/provider" == topic:
                provider = decode_payload(payload)
                if isinstance(provider, dict) and provider.get("type") == "voltego":
                    removed.append(topic)
                    return {topic: NO_MODULE}
            return None

        self._loop_all_received_topics(upgrade)
        if removed:
            pub_system_message(
                {}, "Der Strompreis-Anbieter Voltego hat den Betrieb eingestellt und wurde entfernt. Bitte unter "
                "Einstellungen -> Konfiguration -> Energiekosten einen anderen Anbieter wählen.", MessageType.WARNING)
        self._append_datastore_version(163)

    def upgrade_datastore_164(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            # Add the forecast and price diagram to the koala carousel order so it also appears for existing
            # installations.
            if topic == "openWB/general/web_theme":
                configuration_payload = decode_payload(payload)
                if configuration_payload.get("type") == "koala":
                    configuration = configuration_payload.setdefault("configuration", {})
                    slide_order = configuration.get("top_carousel_slide_order")
                    if "forecast_price_chart" not in slide_order:
                        slide_order.append("forecast_price_chart")
                    else:
                        return None
                    configuration["top_carousel_slide_order"] = slide_order
                    return {topic: configuration_payload}
            return None
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(164)

    def upgrade_datastore_165(self) -> None:
        """Energiekosten: Aus den festen Preisen openWB/general/prices/{grid,pv,bat} werden Anbieter und die
        Abrechnungsart der Ladekosten. Die Einspeisevergütung wird mit den Standardwerten angelegt.
        - Ohne Stromtarif wird der bisherige Netzbezugspreis als fester Stromtarif (fixed_price) angelegt. Ein fester
          Preis schaltet das preisbasierte Laden nicht frei, das Verhalten der Regelung ändert sich dadurch nicht.
        - Waren alle drei Preise ohne Stromtarif und ohne Netzentgelte gleich, wurde bisher mit einem festen Preis
          abgerechnet -> cost_mode fixed.
        - Mit Netzentgelten, aber ohne Stromtarif, war die Netzentgelt-Preisliste bisher die kombinierte Preisliste.
          Es wird kein fester Tarif angelegt, cost_mode bleibt mix und ein Hinweis erscheint.
        - Die Anbieter fixed_hours bekommen ihre neuen Bezeichnungen."""
        def price(name: str, default: float) -> float:
            payload = self.all_received_topics.get(f"openWB/general/prices/{name}")
            value = decode_payload(payload) if payload is not None else None
            return default if value is None else value

        def fixed_hours_provider(name: str, price: float) -> dict:
            """Fester Preis als fixed_hours-Anbieter (ohne Zeitfenster). Bewusst nicht aus den Modul-Klassen erzeugt,
            damit die Migration unabhängig von späteren Änderungen an diesen Klassen bleibt."""
            return {"type": "fixed_hours",
                    "name": name,
                    "official": False,
                    "configuration": {"default_price": price, "tariffs": [], "update_hours": list(range(24))}}

        # bisherige Standardpreise in €/Wh
        grid = price("grid", 0.0003)
        pv = price("pv", 0.00015)
        bat = price("bat", 0.0002)
        modified_topics = {}

        tariff_topic = "openWB/optional/ep/flexible_tariff/provider"
        tariff_payload = self.all_received_topics.get(tariff_topic)
        tariff = decode_payload(tariff_payload) if tariff_payload is not None else None
        tariff_configured = isinstance(tariff, dict) and tariff.get("type") is not None

        grid_fee_topic = "openWB/optional/ep/grid_fee/provider"
        grid_fee_payload = self.all_received_topics.get(grid_fee_topic)
        grid_fee = decode_payload(grid_fee_payload) if grid_fee_payload is not None else None
        grid_fee_configured = isinstance(grid_fee, dict) and grid_fee.get("type") is not None
        # Netzentgelte ohne Stromtarif: Die Netzentgelt-Preisliste war bisher die kombinierte Preisliste. Damit sich die
        # Ladekosten nicht still ändern, wird kein fester Tarif angelegt und weiter nach Strommix abgerechnet.
        grid_fee_only = grid_fee_configured and not tariff_configured

        if not tariff_configured and not grid_fee_only:
            modified_topics[tariff_topic] = {"type": "fixed_price",
                                             "name": "Fester Preis",
                                             "official": True,
                                             "configuration": {"default_price": grid,
                                                               "update_hours": list(range(24))}}
        elif tariff_configured and tariff.get("type") == "fixed_hours":
            tariff["name"] = "Zeitabhängiger Tarif (HT/NT)"
            modified_topics[tariff_topic] = tariff

        if grid_fee_configured and grid_fee.get("type") == "fixed_hours":
            grid_fee["name"] = "Feste Netzentgelte (z.B. §14a EnWG Modul 3)"
            modified_topics[grid_fee_topic] = grid_fee

        modified_topics["openWB/optional/ep/pv_price/provider"] = fixed_hours_provider(
            "Fester Preis für Erzeugung", pv)
        modified_topics["openWB/optional/ep/bat_price/provider"] = fixed_hours_provider(
            "Fester Preis für Speicherentladung", bat)
        fixed_billing = not tariff_configured and not grid_fee_only and grid == pv == bat
        modified_topics["openWB/general/prices/cost_mode"] = "fixed" if fixed_billing else "mix"
        modified_topics["openWB/general/prices/fixed_price"] = grid

        for topic, payload in modified_topics.items():
            self.__update_topic(topic, payload)
        if grid_fee_only:
            pub_system_message(
                {}, "Die Preiseinstellungen wurden neu strukturiert. Es sind Netzentgelte, aber kein Stromtarif "
                "konfiguriert. Bitte unter Einstellungen -> Konfiguration -> Energiekosten prüfen, ob ein Stromtarif "
                "für die Berechnung der Ladekosten ergänzt werden soll.", MessageType.WARNING)
        if fixed_billing:
            pub_system_message(
                {}, "Die Preiseinstellungen wurden neu strukturiert. Da Netz-, PV- und Speicherpreis bisher gleich "
                "waren, werden die Ladekosten mit einem eigenen Preis berechnet. Sollen unterschiedliche Preise für "
                "PV und Speicher berücksichtigt werden, bitte unter Einstellungen -> Konfiguration -> Energiekosten "
                "die Berechnung der Ladekosten auf Strommix umstellen.", MessageType.WARNING)
        self._append_datastore_version(165)

    def upgrade_datastore_166(self) -> None:
        """Die Abrufzeiten der Strompreisanbieter stehen jetzt im Code (Standard 14 Uhr), update_hours aus den
        gespeicherten Konfigurationen entfernen."""
        def upgrade(topic: str, payload) -> Optional[dict]:
            if topic in tuple(f"openWB/optional/ep/{channel}/provider" for channel in (
                    "flexible_tariff", "grid_fee", "pv_price", "bat_price", "feed_in_price", "cp_price")):
                provider = decode_payload(payload)
                configuration = provider.get("configuration") if isinstance(provider, dict) else None
                if isinstance(configuration, dict) and "update_hours" in configuration:
                    del configuration["update_hours"]
                    return {topic: provider}
            return None

        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(166)

    def upgrade_datastore_167(self) -> None:
        """Daikin Air2Air: konfigurierbare Smart-Grid-Registerzustände ergänzen."""
        def upgrade(topic: str, payload) -> Optional[dict]:
            if re.fullmatch(r"openWB/consumer/[0-9]+/module", topic) is None:
                return None
            module_config = decode_payload(payload)
            if not isinstance(module_config, dict) or module_config.get("type") != "daikin_homehub_air2air":
                return None
            configuration = module_config.get("configuration")
            if not isinstance(configuration, dict):
                return None
            updated = False
            if "switch_on_state" not in configuration:
                configuration["switch_on_state"] = 2
                updated = True
            if "switch_off_state" not in configuration:
                configuration["switch_off_state"] = 0
                updated = True
            return {topic: module_config} if updated else None

        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(167)

    def upgrade_datastore_168(self) -> None:
        """Kennzeichnung bereits getrennter PV-Leistung in vorhandenen Wechselrichter-Konfigurationen ergänzen."""

        config_types = {
            "e3dc": E3dcInverterConfiguration,
            "fronius_http_api": FroniusInverterConfiguration,
            "fronius_sunspec": FroniusSunspecInverterConfiguration,
            "rct": RctInverterConfiguration,
        }

        def upgrade(topic: str, payload) -> Optional[dict]:
            match = re.fullmatch(r"openWB/system/device/([0-9]+)/component/[0-9]+/config", topic)
            if match is None:
                return None
            device_topic = f"openWB/system/device/{match.group(1)}/config"
            device = decode_payload(self.all_received_topics.get(device_topic))
            if not isinstance(device, dict) or device.get("type") not in config_types:
                return None
            component = decode_payload(payload)
            if component.get("type") != "inverter":
                return None
            configuration = component["configuration"]
            config = dataclass_from_dict(config_types[device["type"]], configuration)
            if configuration.get("inverter_reports_pv_power") is config.inverter_reports_pv_power:
                return None
            configuration["inverter_reports_pv_power"] = config.inverter_reports_pv_power
            return {topic: component}

        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(168)

    def upgrade_datastore_169(self) -> None:
        """Das bisherige Qt-Display-Theme heißt jetzt Native."""
        def upgrade(topic: str, payload) -> Optional[dict]:
            if topic != "openWB/optional/int_display/theme":
                return None
            theme = decode_payload(payload)
            if isinstance(theme, dict) and theme.get("type") == "qt_display":
                theme["type"] = "native"
                theme["name"] = "Native"
                return {topic: theme}
            return None

        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(169)

    def upgrade_datastore_170(self) -> None:
        """Netzentgelte: Ob der Stromtarif ein Netzentgelt enthält, wird bei den Netzentgelten eingestellt
        (included_in_tariff) und nicht mehr beim Tibber-Tarif (includes_grid_fee). Das Standardverhalten bleibt
        erhalten (enthalten), nur ein bei Tibber abgewähltes Netzentgelt wird übernommen."""
        tariff_topic = "openWB/optional/ep/flexible_tariff/provider"
        tariff_payload = self.all_received_topics.get(tariff_topic)
        tariff = decode_payload(tariff_payload) if tariff_payload is not None else None
        has_legacy_value = isinstance(tariff, dict) and isinstance(tariff.get("configuration"), dict)
        included = (tariff["configuration"].get("includes_grid_fee", True) is not False) if has_legacy_value else True

        # Erst die Netzentgelte schreiben, dann den alten Wert entfernen (bei Abbruch dazwischen bleibt er erhalten).
        grid_fee_topic = "openWB/optional/ep/grid_fee/provider"
        grid_fee_payload = self.all_received_topics.get(grid_fee_topic)
        grid_fee = decode_payload(grid_fee_payload) if grid_fee_payload is not None else None
        if (isinstance(grid_fee, dict) and grid_fee.get("type") is not None and
                isinstance(grid_fee.get("configuration"), dict)):
            grid_fee["configuration"].setdefault("included_in_tariff", included)
            self.__update_topic(grid_fee_topic, grid_fee)
        if has_legacy_value:
            tariff["configuration"].pop("includes_grid_fee", None)
            self.__update_topic(tariff_topic, tariff)
        self._append_datastore_version(170)

    def upgrade_datastore_171(self) -> None:
        """Leistungsgrenze für bestehende Zwischenzähler aus den Phasenstromgrenzen initialisieren."""
        hierarchy = decode_payload(self.all_received_topics.get("openWB/counter/get/hierarchy"))
        if hierarchy and hierarchy[0]["type"] == ComponentType.COUNTER.value:
            entries = list(hierarchy[0]["children"])
            while entries:
                entry = entries.pop()
                entries.extend(entry["children"])
                if entry["type"] != ComponentType.COUNTER.value:
                    continue
                config_topic = f'openWB/counter/{entry["id"]}/config'
                max_currents = decode_payload(self.all_received_topics.get(f"{config_topic}/max_currents"))
                if (not isinstance(max_currents, list) or len(max_currents) != 3 or
                        not all(type(current) is int and current >= 0 for current in max_currents)):
                    log.warning("Keine gültigen Phasenstromgrenzen für %s gefunden.", config_topic)
                    continue
                # Für die Anzeige in 0,1-kW-Schritten in der UI abrunden.
                max_total_power = (230 * sum(max_currents) // 100) * 100
                self.__update_topic(f"{config_topic}/max_total_power", max_total_power)
        self._append_datastore_version(171)

    def upgrade_datastore_172(self) -> None:
        def upgrade(topic: str, payload) -> Optional[dict]:
            # Koala: Einstellung für die Strompreis-Plakette am EVU-Symbol auch bei bestehenden Installationen
            # ergänzen (Standard an), ein bereits gesetzter Wert bleibt erhalten.
            if topic == "openWB/general/web_theme":
                configuration_payload = decode_payload(payload)
                if configuration_payload.get("type") == "koala":
                    configuration = configuration_payload.setdefault("configuration", {})
                    if "show_price_badge" not in configuration:
                        configuration["show_price_badge"] = True
                        return {topic: configuration_payload}
            return None
        self._loop_all_received_topics(upgrade)
        self._append_datastore_version(172)

    def upgrade_datastore_173(self) -> None:
        migration_successful = True

        def upgrade(topic: str, payload) -> Optional[dict]:
            nonlocal migration_successful
            try:
                if re.fullmatch(r"openWB/vehicle/[0-9]+/soc_module/config", topic) is None:
                    return None
                config = decode_payload(payload)
                if config.get("type") == "psacc":
                    configuration = config.get("configuration")
                    if not isinstance(configuration, dict):
                        migration_successful = False
                        log.warning(
                            "Ungültige PSACC-Konfiguration für '%s': configuration fehlt oder ist kein Mapping",
                            topic,
                        )
                        return None
                    timeout = configuration.get("timeout")
                    if type(timeout) is not int or timeout < 90:
                        configuration["timeout"] = 90
                    return {topic: config}
                return None
            except Exception:
                migration_successful = False
                log.exception(f"Fehler beim Aktualisieren von '{topic}' mit Payload '{payload}'")
                return None

        self._loop_all_received_topics(upgrade)
        if migration_successful:
            self._append_datastore_version(173)
