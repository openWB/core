import datetime
from typing import List, Optional
from unittest.mock import Mock, patch, mock_open
from control.chargemode import Chargemode
from control.ev.charge_template import ChargeTemplate
import dataclass_utils
from helpermodules import update_config
import json
from pathlib import Path

import pytest
from helpermodules.update_config import UpdateConfig
from helpermodules.utils.topic_parser import decode_payload


ALL_RECEIVED_TOPICS = {
    'openWB/chargepoint/5/get/voltages': b'[230.2,230.2,230.2]',
    'openWB/chargepoint/3/get/state_str': b'"Keine Ladung, da kein Auto angesteckt ist."',
    'openWB/chargepoint/3/config': (b'{"name": "Standard-Ladepunkt", "type": "mqtt", "ev": 0, "template": 0,'
                                    b'"connected_phases": 3, "phase_1": 1, "auto_phase_switch_hw": false, '
                                    b'"control_pilot_interruption_hw": false, "id": 3, "connection_module": '
                                    b'{"type": "mqtt", "name": "MQTT-Ladepunkt", "configuration": {}}, '
                                    b'"power_module": {}}'),
    'openWB/chargepoint/get/power': b'0',
    'openWB/chargepoint/template/0': (b'{"autolock": {"active": false, "plans": {}, "wait_for_charging_end": false}, '
                                      b'"name": "Standard Ladepunkt-Profil" '
                                      b'"valid_tags": [], "id": 0}'),
    'openWB/optional/int_display/theme': b'"cards"'}


def test_remove_invalid_topics(mock_pub):
    # setup
    update_config = UpdateConfig()
    update_config.all_received_topics = ALL_RECEIVED_TOPICS

    # execution
    update_config._remove_invalid_topics()

    # evaluation
    assert len(mock_pub.method_calls) == 2
    assert mock_pub.method_calls[0][1][0] == 'openWB/chargepoint/5/get/voltages'
    assert mock_pub.method_calls[1][1][0] == 'openWB/optional/int_display/theme'


@pytest.mark.parametrize("payload", [None, b"null", b"true", b"false"])
def test_startup_initializes_update_feedback_only_if_missing(payload, mock_pub):
    updater = UpdateConfig()
    topic = "openWB/system/update_feedback"
    if payload is not None:
        updater.all_received_topics[topic] = payload

    updater._UpdateConfig__remove_outdated_topics()
    updater._remove_invalid_topics()
    updater._UpdateConfig__pub_missing_defaults()

    assert updater.all_received_topics[topic] == payload
    feedback_calls = [call.args for call in mock_pub.pub.call_args_list if call.args[0] == topic]
    assert feedback_calls == ([(topic, None)] if payload is None else [])

    mock_pub.reset_mock()
    updater._UpdateConfig__pub_missing_defaults()
    mock_pub.pub.assert_not_called()


def test_startup_cleanup_keeps_ocpp_server_binding(mock_pub):
    updater = UpdateConfig()
    settings = {"url": "wss://old.example/ocpp", "subprotocol": "ocpp1.6"}
    topic = "openWB/chargepoint/1/get/ocpp/last_connection_settings"
    updater.all_received_topics = {
        "openWB/chargepoint/1/config": b'{}',
        topic: json.dumps(settings).encode(),
    }

    updater._UpdateConfig__remove_outdated_topics()
    updater._remove_invalid_topics()

    assert json.loads(updater.all_received_topics[topic]) == settings
    mock_pub.pub.assert_not_called()


def test_pub_missing_defaults_expands_chargepoint_topics(mock_pub, monkeypatch):
    update_con = UpdateConfig()
    update_con.all_received_topics = {
        "openWB/chargepoint/1/config": b'{}',
        "openWB/chargepoint/10/config": b'{}',
        "openWB/chargepoint/2/get/voltages": b'[]',
    }
    monkeypatch.setattr(UpdateConfig, "default_topic", (
        ("openWB/counter/get/hierarchy", []),
    ))
    monkeypatch.setattr(UpdateConfig, "default_topics_with_wildcards", (
        ("openWB/chargepoint/{}/get/ocpp/connected", False),
        ("openWB/chargepoint/{}/get/ocpp/authorization_flow_status", None),
    ))

    update_con._UpdateConfig__pub_missing_defaults()

    published_defaults = {
        call.args[0]: call.args[1]
        for call in mock_pub.pub.call_args_list
    }
    assert published_defaults == {
        "openWB/counter/get/hierarchy": [],
        "openWB/chargepoint/1/get/ocpp/connected": False,
        "openWB/chargepoint/1/get/ocpp/authorization_flow_status": None,
        "openWB/chargepoint/2/get/ocpp/connected": False,
        "openWB/chargepoint/2/get/ocpp/authorization_flow_status": None,
        "openWB/chargepoint/10/get/ocpp/connected": False,
        "openWB/chargepoint/10/get/ocpp/authorization_flow_status": None,
    }


def test_pub_missing_defaults_expands_non_chargepoint_topics(mock_pub, monkeypatch):
    update_con = UpdateConfig()
    update_con.all_received_topics = {
        "openWB/vehicle/2/name": b'"EV 2"',
        "openWB/vehicle/12/config": b'{}',
        "openWB/counter/3/config": b'{}',
    }
    monkeypatch.setattr(UpdateConfig, "default_topic", ())
    monkeypatch.setattr(UpdateConfig, "default_topics_with_wildcards", (
        ("openWB/vehicle/{}/get/soc", 0),
    ))

    update_con._UpdateConfig__pub_missing_defaults()

    published_topics = {call.args[0] for call in mock_pub.pub.call_args_list}
    assert published_topics == {
        "openWB/vehicle/2/get/soc",
        "openWB/vehicle/12/get/soc",
    }


@pytest.mark.parametrize("index_test_template, expected_index", [
    pytest.param(0, [2, 1], id="IDs korrekt"),
    pytest.param(1, [0, 3], id="IDs gleich"),
    pytest.param(2, [], id="keine Pläne"),
])
def test_upgrade_datastore_94(index_test_template, expected_index):
    update_con = UpdateConfig()
    update_con.all_received_topics = {"openWB/command/max_id/charge_template_scheduled_plan": 2}
    with open(Path(__file__).resolve().parents[0]/"upgrade_datastore_94.json", "r") as f:
        test_data = f.read()
    update_con.all_received_topics.update(json.loads(test_data)[index_test_template])
    update_con.all_received_topics["openWB/system/datastore_version"] = list(range(93))

    update_con.upgrade_datastore_94()

    plan_ids = []
    for plan in update_con.all_received_topics["openWB/vehicle/template/charge_template/0"]["chargemode"][
            "scheduled_charging"]["plans"]:
        plan_ids.append(plan["id"])
    assert plan_ids == expected_index


def test_upgrade_datastore_124_adds_missing_odometer_pattern_for_json_soc_module():
    update_con = UpdateConfig()
    update_con.all_received_topics = {
        "openWB/system/datastore_version": list(range(124)),
        "openWB/vehicle/0/soc_module/config": {
            "type": "json",
            "configuration": {
                "url": "https://example.invalid/soc",
                "soc_pattern": ".soc",
            }
        },
        "openWB/vehicle/1/soc_module/config": {
            "type": "homeassistant",
            "configuration": {
                "url": "http://ha.local"
            }
        }
    }

    update_con.upgrade_datastore_124()

    json_config = update_con.all_received_topics["openWB/vehicle/0/soc_module/config"]["configuration"]
    assert "odometer_pattern" in json_config
    assert json_config["odometer_pattern"] is None

    ha_config = update_con.all_received_topics["openWB/vehicle/1/soc_module/config"]["configuration"]
    assert "odometer_pattern" not in ha_config


def test_upgrade_datastore_147_cleans_up_fronius_module():
    update_con = UpdateConfig()
    update_con.all_received_topics = {
        "openWB/system/datastore_version": list(range(141)),
        "openWB/system/device/0/config": {
            "name": "Fronius",
            "type": "fronius",
            "id": 0,
            "vendor": "fronius",
            "configuration": {"ip_address": "192.168.1.10"}
        },
        "openWB/system/device/1/config": {
            "name": "Some other device",
            "type": "sma_sunny_boy",
            "id": 1,
            "vendor": "sma",
            "configuration": {}
        },
        "openWB/system/device/0/component/1/config": {
            "name": "Sekundärer Wechselrichter",
            "type": "inverter_secondary",
            "id": 1,
            "configuration": {"id": 2}
        },
        "openWB/system/device/0/component/2/config": {
            "name": "Fronius Speicher",
            "type": "bat",
            "id": 2,
            "configuration": {"meter_id": 0}
        },
        "openWB/system/device/0/component/3/config": {
            "name": "Fronius S0 Zähler",
            "type": "counter_s0",
            "id": 3,
            "configuration": {}
        },
        "openWB/system/device/1/component/1/config": {
            "name": "Fronius SM Zähler",
            "type": "counter_sm",
            "id": 1,
            "configuration": {"meter_id": 1, "variant": 2}
        }
    }

    update_con.upgrade_datastore_147()

    assert update_con.all_received_topics["openWB/system/device/0/config"]["type"] == "fronius_http_api"
    assert update_con.all_received_topics["openWB/system/device/1/config"]["type"] == "sma_sunny_boy"

    migrated_inverter = update_con.all_received_topics["openWB/system/device/0/component/1/config"]
    assert migrated_inverter["type"] == "inverter"
    assert migrated_inverter["configuration"] == {"secondary_id": 2}

    unaffected_bat = update_con.all_received_topics["openWB/system/device/0/component/2/config"]
    assert unaffected_bat["type"] == "bat"

    s0_migrated = update_con.all_received_topics["openWB/system/device/0/component/3/config"]
    assert s0_migrated["type"] == "counter"
    assert s0_migrated["configuration"] == {"variant": 3, "meter_id": 0}

    sm_migrated = update_con.all_received_topics["openWB/system/device/1/component/1/config"]
    assert sm_migrated["type"] == "counter"
    assert sm_migrated["configuration"] == {"meter_id": 1, "variant": 2}


@pytest.mark.parametrize("name", [
    "happy_path",
    "missing_prices_dict",
    "empty_entry"])
def test_upgrade_datastore_122(name, monkeypatch):
    if name == "happy_path":
        log_content = {
            "entries": [
                {
                    "prices": {}, "cp": {"cp1": {}}, "ev": {"ev1": {}}, "counter": {"counter1": {}},
                    "pv": {"pv1": {}}, "bat": {"bat1": {}}, "hc": {"all": {}}
                }
            ]
        }
        expected_content = {
            "entries": [
                {
                    "prices": {"fault_state": None}, "cp": {"cp1": {"fault_state": None}},
                    "ev": {"ev1": {"fault_state": None}}, "counter": {"counter1": {"fault_state": None}},
                    "pv": {"pv1": {"fault_state": None}}, "bat": {"bat1": {"fault_state": None}},
                    "hc": {"all": {"fault_state": None}}
                }
            ]
        }
    elif name == "missing_prices_dict":
        log_content = {
            "entries": [
                {
                    "cp": {"cp1": {}}, "ev": {"ev1": {}}, "counter": {"counter1": {}},
                    "pv": {"pv1": {}}, "bat": {"bat1": {}}, "hc": {"all": {}}
                }
            ]
        }
        expected_content = {
            "entries": [
                {
                    "cp": {"cp1": {"fault_state": None}},
                    "ev": {"ev1": {"fault_state": None}}, "counter": {"counter1": {"fault_state": None}},
                    "pv": {"pv1": {"fault_state": None}}, "bat": {"bat1": {"fault_state": None}},
                    "hc": {"all": {"fault_state": None}}
                }
            ]
        }
    elif name == "empty_entry":
        log_content = {"entries": []}
        expected_content = {"entries": []}
    # Arrange
    uc = UpdateConfig()
    uc.all_received_topics = {"openWB/system/datastore_version": []}

    mock_dump = Mock()
    monkeypatch.setattr(update_config.json, "dump", mock_dump)
    mock_glob = Mock(return_value=["dummy_path"])
    monkeypatch.setattr(update_config.Path, "glob", mock_glob)

    # Act
    with patch("builtins.open", mock_open(read_data=json.dumps(log_content))):
        uc.upgrade_datastore_122()

        # Assert
        assert mock_dump.call_args_list[0].args[0] == expected_content
        assert uc.all_received_topics["openWB/system/datastore_version"] == [122]


def test_upgrade_datastore_125_converts_only_tariff_prices_and_persists(mock_pub):
    uc = UpdateConfig()
    uc.all_received_topics = {
        "openWB/optional/ep/flexible_tariff/provider": {
            "type": "fixed_hours",
            "configuration": {
                "tariffs": [
                    {"price": 0.15},
                    {"price": 0.09},
                ],
                "default_price": 0.01,
            },
        },
        "openWB/system/datastore_version": [123],
    }

    uc.upgrade_datastore_125()

    provider = uc.all_received_topics["openWB/optional/ep/flexible_tariff/provider"]
    assert provider["configuration"]["tariffs"][0]["price"] == pytest.approx(0.00015)
    assert provider["configuration"]["tariffs"][1]["price"] == pytest.approx(0.00009)
    assert provider["configuration"]["default_price"] == pytest.approx(0.00001)
    assert uc.all_received_topics["openWB/system/datastore_version"] == [123, 125]

    updated_topics = [call.args[0] for call in mock_pub.pub.call_args_list]
    assert "openWB/optional/ep/flexible_tariff/provider" in updated_topics
    assert "openWB/system/datastore_version" in updated_topics


def test_upgrade_datastore_125_converts_energycharts_surcharge(mock_pub):
    uc = UpdateConfig()
    uc.all_received_topics = {
        "openWB/optional/ep/flexible_tariff/provider": {
            "type": "energycharts",
            "configuration": {
                "surcharge": 10,
            },
        },
        "openWB/system/datastore_version": [123],
    }

    uc.upgrade_datastore_125()

    provider = uc.all_received_topics["openWB/optional/ep/flexible_tariff/provider"]
    assert provider["configuration"]["surcharge"] == pytest.approx(0.0001)
    assert uc.all_received_topics["openWB/system/datastore_version"] == [123, 125]
    updated_topics = [call.args[0] for call in mock_pub.pub.call_args_list]
    assert "openWB/optional/ep/flexible_tariff/provider" in updated_topics


def test_upgrade_datastore_154_converts_min_current_to_min_power_and_removes_legacy_field():
    uc = UpdateConfig()
    uc.all_received_topics = {
        "openWB/system/datastore_version": list(range(154)),
        "openWB/consumer/1/config": {
            "connected_phases": 2,
            "max_power": 5000,
            "min_current": 1.5,
        },
    }

    uc.upgrade_datastore_154()

    migrated_config = uc.all_received_topics["openWB/consumer/1/config"]
    assert migrated_config["min_power"] == pytest.approx(690.0)
    assert "min_current" not in migrated_config
    assert 154 in uc.all_received_topics["openWB/system/datastore_version"]


def test_upgrade_datastore_154_keeps_existing_min_power_and_removes_legacy_field():
    uc = UpdateConfig()
    uc.all_received_topics = {
        "openWB/system/datastore_version": list(range(154)),
        "openWB/consumer/2/config": {
            "connected_phases": 3,
            "max_power": 5000,
            "min_power": 1200,
            "min_current": 2,
        },
    }

    uc.upgrade_datastore_154()

    migrated_config = uc.all_received_topics["openWB/consumer/2/config"]
    assert migrated_config["min_power"] == 1200
    assert "min_current" not in migrated_config


def test_upgrade_datastore_125_is_idempotent_for_already_converted_values(mock_pub):
    uc = UpdateConfig()
    uc.all_received_topics = {
        "openWB/optional/ep/flexible_tariff/provider": {
            "type": "energycharts",
            "configuration": {
                "surcharge": 0.00015,
            },
        },
        "openWB/optional/ep/grid_fee/provider": {
            "type": "fixed_hours",
            "configuration": {
                "tariffs": [
                    {"price": 0.00006},
                    {"price": 0.00099},
                ],
                "default_price": 0.00008,
            },
        },
        "openWB/system/datastore_version": [123, 124],
    }

    expected_flexible = json.loads(json.dumps(uc.all_received_topics["openWB/optional/ep/flexible_tariff/provider"]))
    expected_grid_fee = json.loads(json.dumps(uc.all_received_topics["openWB/optional/ep/grid_fee/provider"]))

    uc.upgrade_datastore_125()

    assert uc.all_received_topics["openWB/optional/ep/flexible_tariff/provider"] == expected_flexible
    assert uc.all_received_topics["openWB/optional/ep/grid_fee/provider"] == expected_grid_fee
    assert uc.all_received_topics["openWB/system/datastore_version"] == [123, 124, 125]
    assert mock_pub.pub.call_count == 1  # einmal publishen für Upgrade der Datastore-Version


@pytest.mark.parametrize("ev0_prio, ev0_chargemode, ev1_prio, ev1_chargemode, ev2_prio, ev2_chargemode, expected", [
    pytest.param(False, Chargemode.INSTANT_CHARGING.value, False, Chargemode.INSTANT_CHARGING.value,
                 False, Chargemode.INSTANT_CHARGING.value,
                 [{"type": "group", "children": [{"type": "vehicle", "id": 0},
                                                 {"type": "vehicle", "id": 1},
                                                 {"type": "vehicle", "id": 2}]}],
                 id="alle gleich"),
    pytest.param(False, Chargemode.INSTANT_CHARGING.value, False, Chargemode.INSTANT_CHARGING.value,
                 False, Chargemode.SCHEDULED_CHARGING.value,
                 [{"type": "vehicle", "id": 2},
                  {"type": "group", "children": [{"type": "vehicle", "id": 0}, {"type": "vehicle", "id": 1}]}],
                 id="Lademodi unterschiedlich"),
    pytest.param(False, Chargemode.INSTANT_CHARGING.value, True, Chargemode.INSTANT_CHARGING.value,
                 False, Chargemode.INSTANT_CHARGING.value,
                 [{"type": "vehicle", "id": 1},
                  {"type": "group", "children": [{"type": "vehicle", "id": 0}, {"type": "vehicle", "id": 2}]}],
                 id="Prioritäten unterschiedlich")
]
)
def test_upgrade_datastore_142_ev_chargemode_conversion(ev0_prio: bool,
                                                        ev0_chargemode: str,
                                                        ev1_prio: bool,
                                                        ev1_chargemode: str,
                                                        ev2_prio: bool,
                                                        ev2_chargemode: str,
                                                        expected: List[dict],
                                                        mock_pub: Mock):
    # setup
    ev0_charge_template = ChargeTemplate()
    ev0_charge_template.data.id = 0
    ev0_charge_template.data.chargemode.selected = ev0_chargemode
    ev1_charge_template = ChargeTemplate()
    ev1_charge_template.data.id = 1
    ev1_charge_template.data.chargemode.selected = ev1_chargemode
    ev2_charge_template = ChargeTemplate()
    ev2_charge_template.data.id = 2
    ev2_charge_template.data.chargemode.selected = ev2_chargemode

    uc = UpdateConfig()
    uc.all_received_topics = {
        "openWB/vehicle/0/charge_template": 0,
        "openWB/vehicle/1/charge_template": 1,
        "openWB/vehicle/2/charge_template": 2,
        # Historische Payloads behalten das damalige Prioritätsfeld unabhängig vom aktuellen Datenmodell.
        "openWB/vehicle/template/charge_template/0": {
            **dataclass_utils.asdict(ev0_charge_template.data), "prio": ev0_prio},
        "openWB/vehicle/template/charge_template/1": {
            **dataclass_utils.asdict(ev1_charge_template.data), "prio": ev1_prio},
        "openWB/vehicle/template/charge_template/2": {
            **dataclass_utils.asdict(ev2_charge_template.data), "prio": ev2_prio},
        "openWB/system/datastore_version": [131, 132],
    }

    # execution
    uc.upgrade_datastore_142()

    # evaluation
    assert uc.all_received_topics["openWB/counter/get/loadmanagement_prios"] == expected
    assert uc.all_received_topics["openWB/system/datastore_version"] == [131, 132, 142]
    assert mock_pub.pub.call_count == 2  # Rangfolge und Datastore-Version


def test_upgrade_datastore_155_removes_only_obsolete_template_prio(mock_pub: Mock):
    uc = UpdateConfig()
    priorities = [{"type": "vehicle", "id": 4}]
    uc.all_received_topics = {
        "openWB/vehicle/template/charge_template/0": b'{"prio": true, "name": "A"}',
        "openWB/vehicle/template/charge_template/1": b'{"prio": false, "name": "B"}',
        "openWB/vehicle/template/charge_template/2": {"name": "C"},
        "openWB/chargepoint/0/set/log": {"prio": True},
        "openWB/chargepoint/0/get/connected_vehicle/config": b'{"priority": true, "charge_template": 0}',
        "openWB/chargepoint/1/get/connected_vehicle/config": b'{"priority": false, "charge_template": 1}',
        "openWB/chargepoint/2/get/connected_vehicle/config": {"charge_template": 2},
        "openWB/counter/get/loadmanagement_prios": priorities,
        "openWB/system/datastore_version": list(range(155)),
    }

    uc.upgrade_datastore_155()

    for template_id, name in enumerate(("A", "B", "C")):
        assert uc.all_received_topics[f"openWB/vehicle/template/charge_template/{template_id}"] == {"name": name}
    assert uc.all_received_topics["openWB/chargepoint/0/set/log"] == {"prio": True}
    for cp_id in range(3):
        assert uc.all_received_topics[f"openWB/chargepoint/{cp_id}/get/connected_vehicle/config"] == {
            "charge_template": cp_id}
    assert uc.all_received_topics["openWB/counter/get/loadmanagement_prios"] == priorities
    assert uc.all_received_topics["openWB/system/datastore_version"] == list(range(156))
    assert mock_pub.pub.call_count == 5

    mock_pub.reset_mock()
    uc.upgrade_datastore_155()
    mock_pub.pub.assert_not_called()


def test_upgrade_datastore_157_moves_fixed_hours_weekdays_into_active_times(mock_pub: Mock):
    uc = UpdateConfig()
    uc.all_received_topics = {
        # von 2.2.x über upgrade_datastore_133 migriert: Wochentage neben active_times
        "openWB/optional/ep/flexible_tariff/provider": (
            b'{"type": "fixed_hours", "configuration": {"default_price": 0.0003, "tariffs": [{"name": "NT", '
            b'"price": 0.0002, "active_times": {"dates": [["01-01", "31-12"]], "times": [["00:00", "07:00"]]}, '
            b'"weekdays": [0, 1, 2, 3, 4, 5, 6]}]}}'),
        # nach der Migration in der Oberfläche gespeichert: active_times["weekdays"] bleibt
        "openWB/optional/ep/grid_fee/provider": {
            "type": "fixed_hours",
            "configuration": {"tariffs": [{"name": "Modul 3", "price": 0.0001,
                                           "active_times": {"dates": [["01-01", "31-12"]],
                                                            "times": [["17:00", "20:00"]],
                                                            "weekdays": [0, 1, 2, 3, 4]},
                                           "weekdays": [0, 1, 2, 3, 4, 5, 6]}]}},
        "openWB/system/datastore_version": list(range(157)),
    }

    uc.upgrade_datastore_157()

    flexible_tariff = uc.all_received_topics["openWB/optional/ep/flexible_tariff/provider"]["configuration"][
        "tariffs"][0]
    assert flexible_tariff == {"name": "NT", "price": 0.0002,
                               "active_times": {"dates": [["01-01", "31-12"]], "times": [["00:00", "07:00"]],
                                                "weekdays": [0, 1, 2, 3, 4, 5, 6]}}
    grid_fee_tariff = uc.all_received_topics["openWB/optional/ep/grid_fee/provider"]["configuration"]["tariffs"][0]
    assert "weekdays" not in grid_fee_tariff
    assert grid_fee_tariff["active_times"]["weekdays"] == [0, 1, 2, 3, 4]
    assert uc.all_received_topics["openWB/system/datastore_version"] == list(range(158))
    assert mock_pub.pub.call_count == 3

    mock_pub.reset_mock()
    uc.upgrade_datastore_157()
    mock_pub.pub.assert_not_called()


def test_upgrade_datastore_157_keeps_other_providers(mock_pub: Mock):
    uc = UpdateConfig()
    tibber = {"type": "tibber", "configuration": {"token": "x", "home_id": "y"}}
    uc.all_received_topics = {
        "openWB/optional/ep/flexible_tariff/provider": tibber,
        "openWB/optional/ep/grid_fee/provider": {"type": None, "configuration": {}},
        "openWB/system/datastore_version": list(range(157)),
    }

    uc.upgrade_datastore_157()

    assert uc.all_received_topics["openWB/optional/ep/flexible_tariff/provider"] == tibber
    assert uc.all_received_topics["openWB/system/datastore_version"] == list(range(158))
    assert mock_pub.pub.call_count == 1  # nur Datastore-Version


def test_upgrade_datastore_149_removes_not_controlled_consumers(mock_pub: Mock):
    uc = UpdateConfig()
    uc.all_received_topics = {
        "openWB/consumer/1/usage": {"type": "continuous"},
        "openWB/consumer/2/usage": {"type": "meter_only"},
        "openWB/consumer/4/usage": {"type": "self_controlled"},
        "openWB/counter/get/loadmanagement_prios": [
            {"type": "vehicle", "id": 0},
            {
                "type": "group",
                "label": "Verbraucher",
                "children": [
                    {"type": "consumer", "id": 1},
                    {"type": "consumer", "id": 2},
                    {"type": "consumer", "id": 4},
                ],
            },
            {"type": "consumer", "id": 3},
        ],
        "openWB/system/datastore_version": list(range(149)),
    }

    uc.upgrade_datastore_149()

    assert uc.all_received_topics["openWB/counter/get/loadmanagement_prios"] == [
        {"type": "vehicle", "id": 0},
        {
            "type": "group",
            "label": "Verbraucher",
            "children": [{"type": "consumer", "id": 1}],
        },
        {"type": "consumer", "id": 3},
    ]
    assert uc.all_received_topics["openWB/system/datastore_version"] == list(range(150))
    assert mock_pub.pub.call_count == 2


def test_upgrade_datastore_150_migrates_fixed_hours_weekdays(mock_pub):
    uc = UpdateConfig()
    uc.all_received_topics = {
        "openWB/optional/ep/flexible_tariff/provider": {
            "type": "fixed_hours",
            "configuration": {
                "tariffs": [
                    {
                        "name": "weekdays",
                        "price": 0.1,
                        "active_times": {
                            "dates": [["01-01", "31-12"]],
                            "times": [["00:00", "24:00"]],
                            "weekdays": [1, 2, 3, 4, 5],
                        },
                    },
                    {
                        "name": "weekend",
                        "price": 0.2,
                        "active_times": {
                            "dates": [["01-01", "31-12"]],
                            "times": [["00:00", "24:00"]],
                            "weekdays": [0, 6],
                        },
                    },
                ]
            },
        },
        "openWB/optional/ep/grid_fee/provider": {
            "type": "fixed_hours",
            "configuration": {
                "tariffs": [
                    {
                        "name": "all-days",
                        "price": 0.3,
                        "active_times": {
                            "dates": [["01-01", "31-12"]],
                            "times": [["00:00", "24:00"]],
                            "weekdays": [0, 1, 2, 3, 4, 5, 6],
                        },
                    }
                ]
            },
        },
        "openWB/system/datastore_version": [149],
    }

    uc.upgrade_datastore_150()

    flexible_tariffs = uc.all_received_topics["openWB/optional/ep/flexible_tariff/provider"]["configuration"][
        "tariffs"
    ]
    assert flexible_tariffs[0]["active_times"]["weekdays"] == [0, 1, 2, 3, 4]
    assert flexible_tariffs[1]["active_times"]["weekdays"] == [6, 5]

    grid_fee_tariffs = uc.all_received_topics["openWB/optional/ep/grid_fee/provider"]["configuration"]["tariffs"]
    assert grid_fee_tariffs[0]["active_times"]["weekdays"] == [6, 0, 1, 2, 3, 4, 5]

    assert uc.all_received_topics["openWB/system/datastore_version"] == [149, 150]

    updated_topics = [call.args[0] for call in mock_pub.pub.call_args_list]
    assert "openWB/optional/ep/flexible_tariff/provider" in updated_topics
    assert "openWB/optional/ep/grid_fee/provider" in updated_topics
    assert "openWB/system/datastore_version" in updated_topics


def test_upgrade_datastore_151_removes_linked_extra_meter_counters_from_hierarchy(mock_pub: Mock):
    uc = UpdateConfig()
    uc.all_received_topics = {
        "openWB/consumer/2/extra_meter": 5,
        "openWB/consumer/3/extra_meter": None,
        "openWB/counter/get/hierarchy": [{
            "id": 0,
            "type": "counter",
            "children": [
                {"id": 2, "type": "consumer", "children": []},
                {"id": 5, "type": "counter", "children": []},
                {"id": 6, "type": "counter", "children": []},
            ],
        }],
        "openWB/system/datastore_version": list(range(151)),
    }

    uc.upgrade_datastore_151()


@pytest.mark.parametrize(
    "legacy_reset, expected_active, expected_time, expected_selected, expected_once, expected_chargemode",
    [
        pytest.param(
            {"mode": "never", "time": None, "chargemode": "pv_charging"},
            False,
            None,
            None,
            None,
            "pv_charging",
            id="legacy-never",
        ),
        pytest.param(
            {"mode": "midnight", "time": None, "chargemode": "eco_charging"},
            True,
            "00:00",
            "daily",
            None,
            "eco_charging",
            id="legacy-midnight",
        ),
        pytest.param(
            {"mode": "time", "time": 1735687800, "chargemode": "stop"},
            True,
            datetime.datetime.fromtimestamp(1735687800).strftime("%H:%M"),
            "once",
            datetime.datetime.fromtimestamp(1735687800).strftime("%Y-%m-%d"),
            "stop",
            id="legacy-time-with-timestamp",
        ),
    ],
)
def test_upgrade_datastore_153_migrates_legacy_modes(
    legacy_reset: dict,
    expected_active: bool,
    expected_time: Optional[str],
    expected_selected: Optional[str],
    expected_once: Optional[str],
    expected_chargemode: str,
):
    uc = UpdateConfig()
    uc.all_received_topics = {
        "openWB/consumer/1/usage": {"reset_chargemode": legacy_reset},
        "openWB/system/datastore_version": [152],
    }

    uc.upgrade_datastore_153()

    result = uc.all_received_topics["openWB/consumer/1/usage"]["reset_chargemode"]
    assert result["active"] is expected_active
    if expected_time is not None:
        assert result["time"] == expected_time
    if expected_selected is not None:
        assert result["frequency"]["selected"] == expected_selected
    if expected_once is not None:
        assert result["frequency"]["once"] == expected_once
    assert result["chargemode"] == expected_chargemode
    assert uc.all_received_topics["openWB/system/datastore_version"] == [152, 153]


@pytest.mark.parametrize("provider_type, configuration, expected_configuration, updated", [
    ("energycharts", {"surcharge": 0.0001}, {"surcharge": 0.0001, "price_cap": None}, True),
    ("energycharts", {"price_cap": 0.0002}, {"price_cap": 0.0002}, False),
    ("energycharts", {"price_cap": None}, {"price_cap": None}, False),
    ("tibber", {}, {}, False),
    (None, {}, {}, False),
])
def test_upgrade_datastore_156_adds_energycharts_price_cap(
    mock_pub: Mock, provider_type, configuration, expected_configuration, updated
):
    topic = "openWB/optional/ep/flexible_tariff/provider"
    uc = UpdateConfig()
    uc.all_received_topics = {
        topic: json.dumps({"type": provider_type, "configuration": configuration}).encode(),
        "openWB/system/datastore_version": [155],
    }

    uc.upgrade_datastore_156()

    if updated:
        assert uc.all_received_topics[topic] == {
            "type": provider_type, "configuration": expected_configuration
        }
    else:
        assert json.loads(uc.all_received_topics[topic]) == {
            "type": provider_type, "configuration": expected_configuration
        }
    updated_topics = [call.args[0] for call in mock_pub.pub.call_args_list]
    assert (topic in updated_topics) is updated
    assert uc.all_received_topics["openWB/system/datastore_version"] == [155, 156]


def test_start_filesystem_migrations_launches_one_worker(monkeypatch):
    updater = UpdateConfig()
    popen = Mock()
    monkeypatch.setattr(update_config.subprocess, "Popen", popen)

    updater._UpdateConfig__start_filesystem_migrations()

    popen.assert_called_once_with(
        [update_config.sys.executable, "-m", "helpermodules.filesystem_migrations"],
        cwd=updater.base_path / "packages",
        start_new_session=True,
        stdin=update_config.subprocess.DEVNULL,
        stdout=update_config.subprocess.DEVNULL,
        stderr=update_config.subprocess.DEVNULL,
        close_fds=True,
    )


def test_upgrade_datastore_163_resets_voltego_and_informs_the_user(mock_pub: Mock, monkeypatch: pytest.MonkeyPatch):
    message = Mock()
    monkeypatch.setattr(update_config, "pub_system_message", message)
    uc = UpdateConfig()
    uc.all_received_topics = {
        "openWB/optional/ep/flexible_tariff/provider": {"type": "voltego", "configuration": {"client_id": "x"}},
        "openWB/system/datastore_version": list(range(163)),
    }

    uc.upgrade_datastore_163()

    assert uc.all_received_topics["openWB/optional/ep/flexible_tariff/provider"] == {
        "type": None, "configuration": {}}
    assert uc.all_received_topics["openWB/system/datastore_version"] == list(range(164))
    message.assert_called_once()
    text = message.call_args.args[1]
    assert "Voltego" in text and "einen anderen Anbieter wählen" in text
    assert message.call_args.args[2] == update_config.MessageType.WARNING


def test_upgrade_datastore_163_keeps_other_providers_and_stays_silent(mock_pub: Mock, monkeypatch: pytest.MonkeyPatch):
    message = Mock()
    monkeypatch.setattr(update_config, "pub_system_message", message)
    uc = UpdateConfig()
    uc.all_received_topics = {
        "openWB/optional/ep/flexible_tariff/provider": {"type": "tibber", "configuration": {"token": "x"}},
        "openWB/system/datastore_version": list(range(163)),
    }

    uc.upgrade_datastore_163()

    # gegen ein unabhängiges Literal, nicht gegen dasselbe Objekt
    assert uc.all_received_topics["openWB/optional/ep/flexible_tariff/provider"] == {
        "type": "tibber", "configuration": {"token": "x"}}
    message.assert_not_called()


def _topics_165(grid, pv, bat, tariff, grid_fee=None):
    topics = {
        "openWB/general/prices/grid": grid,
        "openWB/general/prices/pv": pv,
        "openWB/general/prices/bat": bat,
        "openWB/optional/ep/flexible_tariff/provider": tariff,
        "openWB/system/datastore_version": [164],
    }
    if grid_fee is not None:
        topics["openWB/optional/ep/grid_fee/provider"] = grid_fee
    return topics


NO_TARIFF = {"type": None, "configuration": {}}


@pytest.mark.parametrize(
    "grid, pv, bat, tariff, expected_mode, expected_tariff_type",
    [
        pytest.param(0.0003, 0.0002, 0.0001, NO_TARIFF, "mix", "fixed_price", id="no_tariff_different_prices"),
        pytest.param(0.0002, 0.0002, 0.0002, NO_TARIFF, "fixed", "fixed_price", id="no_tariff_all_equal_billing"),
        pytest.param(0.0002, 0.0002, 0.0002, {"type": "awattar", "configuration": {}}, "mix", "awattar",
                     id="tariff_all_equal_stays_mix"),
    ])
def test_upgrade_datastore_165_prices(mock_pub, grid, pv, bat, tariff, expected_mode, expected_tariff_type):
    uc = UpdateConfig()
    uc.all_received_topics = _topics_165(grid, pv, bat, tariff)

    uc.upgrade_datastore_165()

    topics = uc.all_received_topics
    assert topics["openWB/general/prices/cost_mode"] == expected_mode
    assert topics["openWB/general/prices/fixed_price"] == grid
    assert topics["openWB/optional/ep/flexible_tariff/provider"]["type"] == expected_tariff_type
    assert topics["openWB/optional/ep/pv_price/provider"]["configuration"]["default_price"] == pv
    assert topics["openWB/optional/ep/bat_price/provider"]["configuration"]["default_price"] == bat
    assert topics["openWB/system/datastore_version"] == [164, 165]


GRID_FEE = {"type": "fixed_hours", "name": "x", "configuration": {"default_price": 0.00005, "tariffs": []}}


def test_upgrade_datastore_165_grid_fee_without_tariff_keeps_costs_and_informs_the_user(
        mock_pub: Mock, monkeypatch: pytest.MonkeyPatch):
    message = Mock()
    monkeypatch.setattr(update_config, "pub_system_message", message)
    uc = UpdateConfig()
    uc.all_received_topics = _topics_165(0.0002, 0.0002, 0.0002, NO_TARIFF, dict(GRID_FEE))

    uc.upgrade_datastore_165()

    topics = uc.all_received_topics
    assert topics["openWB/optional/ep/flexible_tariff/provider"] == NO_TARIFF
    assert topics["openWB/general/prices/cost_mode"] == "mix"
    assert topics["openWB/general/prices/fixed_price"] == 0.0002
    assert "Netzentgelte, aber kein Stromtarif" in message.call_args[0][1]


def test_upgrade_datastore_165_informs_the_user_about_fixed_billing(mock_pub: Mock, monkeypatch: pytest.MonkeyPatch):
    message = Mock()
    monkeypatch.setattr(update_config, "pub_system_message", message)
    uc = UpdateConfig()
    uc.all_received_topics = _topics_165(0.0002, 0.0002, 0.0002, NO_TARIFF)

    uc.upgrade_datastore_165()

    assert uc.all_received_topics["openWB/general/prices/cost_mode"] == "fixed"
    assert "Strommix umstellen" in message.call_args[0][1]


def test_upgrade_datastore_165_different_prices_do_not_warn(mock_pub: Mock, monkeypatch: pytest.MonkeyPatch):
    message = Mock()
    monkeypatch.setattr(update_config, "pub_system_message", message)
    uc = UpdateConfig()
    uc.all_received_topics = _topics_165(0.0003, 0.00015, 0.0002, NO_TARIFF)

    uc.upgrade_datastore_165()

    message.assert_not_called()


def test_upgrade_datastore_165_tariff_without_provider_gets_old_grid_price_as_fixed_price(mock_pub):
    uc = UpdateConfig()
    uc.all_received_topics = _topics_165(0.00031, 0.00015, 0.0002, NO_TARIFF)

    uc.upgrade_datastore_165()

    tariff = uc.all_received_topics["openWB/optional/ep/flexible_tariff/provider"]
    assert tariff["type"] == "fixed_price"
    assert tariff["name"] == "Fester Preis"
    assert tariff["configuration"]["default_price"] == 0.00031


def test_upgrade_datastore_165_missing_tariff_topic_gets_fixed_price(mock_pub):
    uc = UpdateConfig()
    uc.all_received_topics = {"openWB/system/datastore_version": [158]}

    uc.upgrade_datastore_165()

    tariff = uc.all_received_topics["openWB/optional/ep/flexible_tariff/provider"]
    assert tariff["type"] == "fixed_price"
    assert tariff["configuration"]["default_price"] == 0.0003


def test_upgrade_datastore_165_keeps_dynamic_tariff_unchanged(mock_pub):
    uc = UpdateConfig()
    energycharts = {"name": "Energy-Charts", "type": "energycharts", "official": True,
                    "configuration": {"country": "DE-LU", "surcharge": 0, "net": True, "tax": 19, "price_cap": None}}
    uc.all_received_topics = _topics_165(0.0003, 0.00015, 0.0002, dict(energycharts))

    uc.upgrade_datastore_165()

    assert uc.all_received_topics["openWB/optional/ep/flexible_tariff/provider"] == energycharts


def test_upgrade_datastore_165_renames_fixed_hours_and_keeps_configuration(mock_pub):
    uc = UpdateConfig()
    fixed = {"type": "fixed_hours", "name": "Feste Tarifstunden (z.b. §14a EnWG Modul3)",
             "configuration": {"default_price": 0.0001, "tariffs": [{"price": 0.0002}]}}
    grid_fee = {"type": "fixed_hours", "name": "Feste Tarifstunden (z.b. §14a EnWG Modul3)",
                "configuration": {"default_price": 0.00005, "tariffs": []}}
    uc.all_received_topics = _topics_165(0.0003, 0.00015, 0.0002, fixed, grid_fee)

    uc.upgrade_datastore_165()

    tariff = uc.all_received_topics["openWB/optional/ep/flexible_tariff/provider"]
    assert tariff["type"] == "fixed_hours"
    assert tariff["name"] == "Zeitabhängiger Tarif (HT/NT)"
    assert tariff["configuration"] == fixed["configuration"]
    fee = uc.all_received_topics["openWB/optional/ep/grid_fee/provider"]
    assert fee["name"] == "Feste Netzentgelte (z.B. §14a EnWG Modul 3)"
    assert fee["configuration"] == grid_fee["configuration"]


def test_upgrade_datastore_165_uses_defaults_if_prices_missing(mock_pub):
    uc = UpdateConfig()
    uc.all_received_topics = {"openWB/system/datastore_version": [158]}

    uc.upgrade_datastore_165()

    topics = uc.all_received_topics
    assert topics["openWB/general/prices/cost_mode"] == "mix"
    assert topics["openWB/optional/ep/pv_price/provider"]["configuration"]["default_price"] == 0.00015
    assert topics["openWB/optional/ep/bat_price/provider"]["configuration"]["default_price"] == 0.0002


@pytest.mark.parametrize("source, name, price", [
    pytest.param("pv_price", "Fester Preis für Erzeugung", 0.00015, id="pv"),
    pytest.param("bat_price", "Fester Preis für Speicherentladung", 0.0002, id="bat"),
    pytest.param("feed_in_price", "Feste Einspeisevergütung", 0.00008, id="feed_in"),
    pytest.param("cp_price", "Fester Preis für Rückspeisung aus Ladepunkten", 0.0, id="cp"),
])
def test_default_source_price_providers(source, name, price):
    provider = dict(UpdateConfig.default_topic)[f"openWB/optional/ep/{source}/provider"]

    assert provider["type"] == "fixed_hours"
    assert provider["name"] == name
    assert provider["configuration"]["default_price"] == price
    assert provider["configuration"]["tariffs"] == []


def test_upgrade_datastore_166_removes_update_hours_from_tariff_providers(mock_pub: Mock):
    uc = UpdateConfig()
    uc.all_received_topics = {
        "openWB/optional/ep/flexible_tariff/provider": {
            "type": "ostrom", "configuration": {"client_id": "x", "zip": "12345", "update_hours": [2, 8, 14, 20]}},
        "openWB/optional/ep/grid_fee/provider": {
            "type": "fixed_hours", "configuration": {"default_price": 0.0003, "update_hours": list(range(24))}},
        "openWB/system/datastore_version": list(range(166)),
    }

    uc.upgrade_datastore_166()

    assert uc.all_received_topics["openWB/optional/ep/flexible_tariff/provider"] == {
        "type": "ostrom", "configuration": {"client_id": "x", "zip": "12345"}}
    assert uc.all_received_topics["openWB/optional/ep/grid_fee/provider"] == {
        "type": "fixed_hours", "configuration": {"default_price": 0.0003}}
    assert uc.all_received_topics["openWB/system/datastore_version"] == list(range(167))
    assert mock_pub.pub.call_count == 3

    mock_pub.reset_mock()
    uc.upgrade_datastore_166()
    mock_pub.pub.assert_not_called()


def test_upgrade_datastore_166_removes_update_hours_from_price_channels_and_fixed_price(mock_pub: Mock):
    uc = UpdateConfig()
    channels = ("pv_price", "bat_price", "feed_in_price", "cp_price")
    uc.all_received_topics = {
        f"openWB/optional/ep/{channel}/provider": {
            "type": "fixed_hours",
            "configuration": {"default_price": 0.0001, "tariffs": [], "update_hours": list(range(24))}}
        for channel in channels}
    uc.all_received_topics["openWB/optional/ep/flexible_tariff/provider"] = {
        "type": "fixed_price", "configuration": {"default_price": 0.0003, "update_hours": list(range(24))}}
    uc.all_received_topics["openWB/system/datastore_version"] = list(range(166))

    uc.upgrade_datastore_166()

    for channel in channels:
        assert uc.all_received_topics[f"openWB/optional/ep/{channel}/provider"]["configuration"] == {
            "default_price": 0.0001, "tariffs": []}
    assert uc.all_received_topics["openWB/optional/ep/flexible_tariff/provider"] == {
        "type": "fixed_price", "configuration": {"default_price": 0.0003}}


def test_upgrade_datastore_166_keeps_providers_without_update_hours(mock_pub: Mock):
    uc = UpdateConfig()
    provider = {"type": "awattar", "configuration": {"country": "de"}}
    uc.all_received_topics = {
        "openWB/optional/ep/flexible_tariff/provider": provider,
        "openWB/optional/ep/grid_fee/provider": {"type": None, "configuration": {}},
        "openWB/system/datastore_version": list(range(166)),
    }

    uc.upgrade_datastore_166()

    assert uc.all_received_topics["openWB/optional/ep/flexible_tariff/provider"] == provider
    assert mock_pub.pub.call_count == 1  # nur Datastore-Version


def test_upgrade_datastore_166_keeps_country_and_unit_which_the_themes_read(mock_pub: Mock):
    # die Colors-Themes zeigen für country "ch" Rp statt ct und lesen unit aus der Provider-Konfiguration
    uc = UpdateConfig()
    uc.all_received_topics = {
        "openWB/optional/ep/flexible_tariff/provider": {
            "type": "ekz", "configuration": {"country": "ch", "unit": "Rp", "update_hours": [18, 19]}},
        "openWB/system/datastore_version": list(range(166)),
    }

    uc.upgrade_datastore_166()

    assert uc.all_received_topics["openWB/optional/ep/flexible_tariff/provider"]["configuration"] == {
        "country": "ch", "unit": "Rp"}


def test_upgrade_datastore_167_adds_daikin_switch_states(mock_pub: Mock):
    uc = UpdateConfig()
    uc.all_received_topics = {
        "openWB/consumer/1/module": {
            "type": "daikin_homehub_air2air",
            "configuration": {"ip_address": "192.0.2.1"},
        },
        "openWB/consumer/2/module": {
            "type": "daikin_homehub_air2air",
            "configuration": {"switch_on_state": 3},
        },
        "openWB/consumer/3/module": {
            "type": "daikin_homehub_air2air",
            "configuration": {"switch_on_state": 3, "switch_off_state": 4},
        },
        "openWB/consumer/4/module": {
            "type": "other_consumer",
            "configuration": {},
        },
        "openWB/system/datastore_version": list(range(167)),
    }

    uc.upgrade_datastore_167()

    assert uc.all_received_topics["openWB/consumer/1/module"]["configuration"] == {
        "ip_address": "192.0.2.1",
        "switch_on_state": 2,
        "switch_off_state": 0,
    }
    assert uc.all_received_topics["openWB/consumer/2/module"]["configuration"] == {
        "switch_on_state": 3,
        "switch_off_state": 0,
    }
    assert uc.all_received_topics["openWB/consumer/3/module"]["configuration"] == {
        "switch_on_state": 3,
        "switch_off_state": 4,
    }
    assert uc.all_received_topics["openWB/consumer/4/module"]["configuration"] == {}
    assert uc.all_received_topics["openWB/system/datastore_version"] == list(range(168))
    assert [call.args[0] for call in mock_pub.pub.call_args_list] == [
        "openWB/consumer/1/module",
        "openWB/consumer/2/module",
        "openWB/system/datastore_version",
    ]


@pytest.mark.parametrize("device_type,configuration,expected", [
    ("rct", {}, True),
    ("e3dc", {}, True),
    ("fronius_http_api", {}, True),
    ("fronius_http_api", {"secondary_id": 2}, False),
    ("fronius_sunspec", {"version": 0}, True),
    ("fronius_sunspec", {"version": 1}, False),
])
def test_upgrade_datastore_168_sets_pv_power_flag(mock_pub, device_type, configuration, expected):
    updater = UpdateConfig()
    topic = "openWB/system/device/0/component/1/config"
    bat_topic = "openWB/system/device/0/component/2/config"
    other_topic = "openWB/system/device/1/component/1/config"
    component = {"type": "inverter", "configuration": configuration}
    updater.all_received_topics = {
        "openWB/system/datastore_version": b"[]",
        "openWB/system/device/0/config": json.dumps({"type": device_type}).encode(),
        "openWB/system/device/1/config": b'{"type":"sungrow_sh"}',
        topic: json.dumps(component).encode(),
        bat_topic: b'{"type":"bat","configuration":{}}',
        other_topic: b'{"type":"inverter","configuration":{}}',
    }

    updater.upgrade_datastore_168()

    migrated = updater.all_received_topics[topic]
    assert migrated["configuration"] == {**configuration, "inverter_reports_pv_power": expected}
    assert updater.all_received_topics[bat_topic] == b'{"type":"bat","configuration":{}}'
    assert updater.all_received_topics[other_topic] == b'{"type":"inverter","configuration":{}}'
    assert 168 in updater.all_received_topics["openWB/system/datastore_version"]


@pytest.mark.parametrize("theme,expected", [
    ({"type": "qt_display", "name": "QT Display", "configuration": {"default_view": "energy-flow"}},
     {"type": "native", "name": "Native", "configuration": {"default_view": "energy-flow"}}),
    ({"type": "cards", "name": "Cards", "configuration": {"lock_changes": True}},
     {"type": "cards", "name": "Cards", "configuration": {"lock_changes": True}}),
    ({"type": "native", "name": "Native", "configuration": {}},
     {"type": "native", "name": "Native", "configuration": {}}),
])
def test_upgrade_datastore_169_renames_qt_display(mock_pub, theme, expected):
    updater = UpdateConfig()
    topic = "openWB/optional/int_display/theme"
    updater.all_received_topics = {
        "openWB/system/datastore_version": list(range(169)),
        topic: json.dumps(theme).encode(),
    }

    updater.upgrade_datastore_169()

    assert decode_payload(updater.all_received_topics[topic]) == expected
    assert updater.all_received_topics["openWB/system/datastore_version"] == list(range(170))
    assert [call.args[0] for call in mock_pub.pub.call_args_list] == (
        [topic, "openWB/system/datastore_version"] if theme["type"] == "qt_display"
        else ["openWB/system/datastore_version"]
    )


GRID_FEE_169 = {"type": "fixed_hours", "configuration": {"default_price": 0.00005, "tariffs": []}}


@pytest.mark.parametrize("tariff_configuration, expected", [
    pytest.param({"token": "x"}, True, id="default_included"),
    pytest.param({"token": "x", "includes_grid_fee": True}, True, id="tibber_included"),
    pytest.param({"token": "x", "includes_grid_fee": False}, False, id="tibber_not_included"),
])
def test_upgrade_datastore_170_moves_includes_grid_fee_to_grid_fee(mock_pub, tariff_configuration, expected):
    uc = UpdateConfig()
    uc.all_received_topics = {
        "openWB/optional/ep/flexible_tariff/provider": {"type": "tibber", "configuration": dict(tariff_configuration)},
        "openWB/optional/ep/grid_fee/provider": {**GRID_FEE_169, "configuration": dict(GRID_FEE_169["configuration"])},
        "openWB/system/datastore_version": [169],
    }

    uc.upgrade_datastore_170()

    topics = uc.all_received_topics
    assert topics["openWB/optional/ep/grid_fee/provider"]["configuration"]["included_in_tariff"] is expected
    assert "includes_grid_fee" not in topics["openWB/optional/ep/flexible_tariff/provider"]["configuration"]
    assert topics["openWB/system/datastore_version"] == [169, 170]


def test_upgrade_datastore_170_without_grid_fee_changes_nothing_else(mock_pub):
    uc = UpdateConfig()
    uc.all_received_topics = {"openWB/optional/ep/grid_fee/provider": {"type": None, "configuration": {}},
                              "openWB/system/datastore_version": [169]}

    uc.upgrade_datastore_170()

    assert uc.all_received_topics["openWB/optional/ep/grid_fee/provider"] == {"type": None, "configuration": {}}
    assert uc.all_received_topics["openWB/system/datastore_version"] == [169, 170]


def test_upgrade_datastore_171_initializes_only_intermediate_meter_limits(mock_pub):
    updater = UpdateConfig()
    hierarchy = [{"id": 8, "type": "counter", "children": [
        {"id": 2, "type": "counter", "children": [
            {"id": 6, "type": "counter", "children": []},
            {"id": 4, "type": "cp", "children": []},
        ]},
    ]}]
    updater.all_received_topics = {
        "openWB/system/datastore_version": list(range(171)),
        "openWB/counter/get/hierarchy": json.dumps(hierarchy).encode(),
        "openWB/counter/8/config/max_currents": b"[63, 63, 63]",
        "openWB/counter/8/config/max_total_power": b"43000",
        "openWB/counter/2/config/max_currents": b"[16, 16, 16]",
        "openWB/counter/2/config/max_total_power": b"24000",
        "openWB/counter/6/config/max_currents": b"[16, 20, 33]",
        "openWB/counter/9/config/max_currents": b"[35, 35, 35]",
        "openWB/counter/9/config/max_total_power": b"24000",
    }

    updater._UpdateConfig__solve_breaking_changes()

    assert updater.all_received_topics["openWB/counter/2/config/max_total_power"] == 11000
    assert updater.all_received_topics["openWB/counter/6/config/max_total_power"] == 15800
    assert updater.all_received_topics["openWB/counter/8/config/max_total_power"] == b"43000"
    assert updater.all_received_topics["openWB/counter/9/config/max_total_power"] == b"24000"
    assert updater.all_received_topics["openWB/system/datastore_version"] == list(range(174))

    updater.all_received_topics["openWB/counter/2/config/max_total_power"] = b"5000"
    updater.all_received_topics["openWB/counter/2/config/max_currents"] = b"[20, 20, 20]"
    mock_pub.reset_mock()

    updater._UpdateConfig__solve_breaking_changes()

    mock_pub.pub.assert_not_called()
    assert updater.all_received_topics["openWB/counter/2/config/max_total_power"] == b"5000"


@pytest.mark.parametrize("theme, expected", [
    pytest.param({"type": "koala", "configuration": {"history_chart_range": 3600}}, True, id="Koala ohne Einstellung"),
    pytest.param({"type": "koala", "configuration": {"show_price_badge": False}}, False, id="Koala abgeschaltet"),
    pytest.param({"type": "koala"}, True, id="Koala ohne configuration"),
])
def test_upgrade_datastore_172_koala_price_badge(theme, expected):
    updater = UpdateConfig()
    updater.all_received_topics = {
        "openWB/system/datastore_version": list(range(172)),
        "openWB/general/web_theme": json.dumps(theme).encode(),
    }

    updater.upgrade_datastore_172()

    web_theme = decode_payload(updater.all_received_topics["openWB/general/web_theme"])
    assert web_theme["configuration"]["show_price_badge"] is expected
    assert updater.all_received_topics["openWB/system/datastore_version"] == list(range(173))


def test_upgrade_datastore_172_other_theme_unchanged():
    updater = UpdateConfig()
    payload = json.dumps({"type": "standard_legacy", "configuration": {}}).encode()
    updater.all_received_topics = {
        "openWB/system/datastore_version": list(range(172)),
        "openWB/general/web_theme": payload,
    }

    updater.upgrade_datastore_172()

    assert updater.all_received_topics["openWB/general/web_theme"] == payload
    assert updater.all_received_topics["openWB/system/datastore_version"] == list(range(173))


@pytest.mark.parametrize("timeout, expected_timeout", [
    (30, 90),
    (90, 90),
    (120, 120),
])
def test_upgrade_datastore_173_sets_psacc_timeout(timeout, expected_timeout):
    updater = UpdateConfig()
    topic = "openWB/vehicle/0/soc_module/config"
    updater.all_received_topics = {
        "openWB/system/datastore_version": list(range(173)),
        topic: json.dumps({"type": "psacc", "configuration": {"timeout": timeout}}).encode(),
    }

    updater.upgrade_datastore_173()

    assert decode_payload(updater.all_received_topics[topic]) == {
        "type": "psacc",
        "configuration": {"timeout": expected_timeout},
    }
    assert updater.all_received_topics["openWB/system/datastore_version"] == list(range(174))


@pytest.mark.parametrize("config", [
    {"type": "psacc"},
    {"type": "psacc", "configuration": None},
    {"type": "psacc", "configuration": "invalid"},
    {"type": "psacc", "configuration": []},
])
def test_upgrade_datastore_173_does_not_record_version_for_invalid_psacc_configuration(config):
    updater = UpdateConfig()
    topic = "openWB/vehicle/0/soc_module/config"
    updater.all_received_topics = {
        "openWB/system/datastore_version": list(range(173)),
        topic: json.dumps(config).encode(),
    }

    updater.upgrade_datastore_173()

    assert decode_payload(updater.all_received_topics[topic]) == config
    assert updater.all_received_topics["openWB/system/datastore_version"] == list(range(173))
