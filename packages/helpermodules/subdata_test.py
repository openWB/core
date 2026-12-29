import json
from threading import Event
from types import SimpleNamespace
from typing import Dict, List
from unittest.mock import Mock

import pytest

from control.consumer.consumer import Consumer
from control.consumer.usage import ConsumerUsage
from control.counter_all.counter_all import CounterAll
from control.optional import Optional
from helpermodules.subdata import SubData
from modules.consumers.shelly.shelly_pm.config import ShellyPM


@pytest.mark.parametrize("change", ["ski", "remote_ski", "port", "unchanged", "delete"])
def test_eebus_config_change_stops_old_client_before_reinitialization(change, monkeypatch):
    from dataclass_utils import asdict
    from modules.io_devices.eebus import api
    from modules.io_devices.eebus.config import CertInfo, Eebus, EebusConfiguration

    subdata = SubData.__new__(SubData)
    subdata.event_subdata_initialized = Mock()
    subdata.event_subdata_initialized.is_set.return_value = True
    config = Eebus(id=3, configuration=EebusConfiguration(cert_info=CertInfo(client_ski="old-ski")))
    old_io = Mock(config=config)
    other_io = Mock()
    devices = {"io3": old_io, "io4": other_io}
    payload = asdict(config)
    if change == "ski":
        payload["configuration"]["cert_info"]["client_ski"] = "new-ski"
    elif change == "remote_ski":
        payload["configuration"]["remote_ski"] = "new-remote-ski"
    elif change == "port":
        payload["configuration"]["port"] = 4713
    elif change == "delete":
        payload = ""

    new_io = Mock()

    def create_io(new_config):
        old_io.shutdown.assert_called_once_with()
        assert asdict(new_config) == payload
        return new_io

    factory = Mock(side_effect=create_io)
    monkeypatch.setattr(api, "create_io", factory)
    msg = Mock(topic="openWB/system/io/3/config", payload=json.dumps(payload).encode())

    subdata.process_system_topic(Mock(), devices, msg)

    other_io.shutdown.assert_not_called()
    if change == "unchanged":
        old_io.shutdown.assert_not_called()
        factory.assert_not_called()
        assert devices["io3"] is old_io
    elif change == "delete":
        old_io.shutdown.assert_called_once_with()
        factory.assert_not_called()
        assert "io3" not in devices
    else:
        old_io.shutdown.assert_called_once_with()
        factory.assert_called_once()
        assert devices["io3"] is new_io


@pytest.mark.parametrize(
    "usage_type, loadmanagement_prios, expected_loadmanagement_prios, expected_changed",
    [
        pytest.param(
            ConsumerUsage.SUSPENDABLE_TUNABLE,
            [],
            [{"type": "consumer", "id": 2}],
            True,
            id="add controllable consumer",
        ),
        pytest.param(
            ConsumerUsage.CONTINUOUS,
            [{"type": "group", "label": "Gruppe", "children": [{"type": "consumer", "id": 2}]}],
            [{"type": "group", "label": "Gruppe", "children": [{"type": "consumer", "id": 2}]}],
            False,
            id="do not duplicate grouped consumer",
        ),
        pytest.param(
            ConsumerUsage.METER_ONLY,
            [{"type": "group", "label": "Gruppe", "children": [{"type": "consumer", "id": 2}]}],
            [],
            True,
            id="remove meter-only consumer from group",
        ),
        pytest.param(
            ConsumerUsage.METER_ONLY,
            [],
            [],
            False,
            id="ignore absent meter-only consumer",
        ),
        pytest.param(
            ConsumerUsage.SELF_CONTROLLED,
            [{"type": "consumer", "id": 2}],
            [],
            True,
            id="remove self-controlled consumer",
        ),
    ],
)
def test_process_consumer_usage_updates_loadmanagement_prios(usage_type: ConsumerUsage,
                                                             loadmanagement_prios: List[Dict],
                                                             expected_loadmanagement_prios: List[Dict],
                                                             expected_changed: bool,
                                                             monkeypatch: pytest.MonkeyPatch,
                                                             mock_pub: Mock):
    subdata = SubData.__new__(SubData)
    subdata.event_subdata_initialized = Mock()
    subdata.event_subdata_initialized.is_set.return_value = True
    counter_all_data = CounterAll()
    counter_all_data.data.get.loadmanagement_prios = loadmanagement_prios
    monkeypatch.setattr(SubData, "counter_all_data", counter_all_data)
    consumers = {"consumer2": Consumer(2)}
    msg = Mock(
        topic="openWB/consumer/2/usage",
        payload=json.dumps({"type": usage_type.value}).encode("utf-8"),
    )

    subdata.process_consumer_topic(Mock(), consumers, msg)

    assert consumers["consumer2"].data.usage.type == usage_type
    assert counter_all_data.data.get.loadmanagement_prios == expected_loadmanagement_prios
    if expected_changed:
        mock_pub.pub.assert_called_once_with(
            "openWB/set/counter/get/loadmanagement_prios", expected_loadmanagement_prios)
    else:
        mock_pub.pub.assert_not_called()


def test_process_consumer_usage_does_not_update_loadmanagement_prios_on_startup(monkeypatch: pytest.MonkeyPatch,
                                                                                mock_pub: Mock):
    subdata = SubData.__new__(SubData)
    subdata.event_subdata_initialized = Mock()
    subdata.event_subdata_initialized.is_set.return_value = False
    counter_all_data = CounterAll()
    counter_all_data.data.get.loadmanagement_prios = [{"type": "consumer", "id": 2}]
    monkeypatch.setattr(SubData, "counter_all_data", counter_all_data)
    consumers = {"consumer2": Consumer(2)}
    msg = Mock(
        topic="openWB/consumer/2/usage",
        payload=json.dumps({"type": ConsumerUsage.METER_ONLY.value}).encode("utf-8"),
    )

    subdata.process_consumer_topic(Mock(), consumers, msg)

    assert consumers["consumer2"].data.usage.type == ConsumerUsage.METER_ONLY
    assert counter_all_data.data.get.loadmanagement_prios == [{"type": "consumer", "id": 2}]
    mock_pub.pub.assert_not_called()


def test_consumer_usage_is_updated_during_module_reload_but_not_initial_startup(monkeypatch, mock_pub):
    subdata = SubData(*[Event() for _ in range(16)])
    monkeypatch.setattr(SubData, "counter_all_data", CounterAll())
    consumers = {"consumer2": Consumer(2)}
    usage_msg = Mock(topic="openWB/consumer/2/usage",
                     payload=json.dumps({"type": ConsumerUsage.SUSPENDABLE_ONOFF.value}).encode(), retain=False)
    system_msg = Mock(topic="openWB/system/subdata_initialized", payload=b"true")
    system_data = {"system": SimpleNamespace(data={})}

    # Live-Nachrichten dürfen vor dem ersten vollständigen Einlesen keine Prioritäten ändern.
    subdata.processing_counter.add_task()
    subdata.process_consumer_topic(Mock(), consumers, usage_msg)
    assert subdata.counter_all_data.data.get.loadmanagement_prios == []
    mock_pub.pub.assert_not_called()

    subdata.process_system_topic(Mock(), system_data, system_msg)
    assert subdata.event_subdata_initialized.is_set()
    mock_pub.reset_mock()

    # Modul-Neuladen im laufenden Betrieb meldet keine neue Initialisierungsaufgabe an.
    module = SimpleNamespace(device_descriptor=SimpleNamespace(configuration_factory=ShellyPM), create_consumer=Mock())
    monkeypatch.setattr("helpermodules.subdata.importlib.import_module", Mock(return_value=module))
    module_msg = Mock(topic="openWB/consumer/2/module", payload=b'{"vendor":"shelly","type":"shelly_pm","id":2}')
    subdata.process_consumer_topic(Mock(), consumers, module_msg)
    assert subdata.event_subdata_initialized.is_set()
    assert subdata.processing_counter.is_done()
    mock_pub.pub.assert_not_called()
    subdata.process_consumer_topic(Mock(), consumers, usage_msg)
    assert subdata.counter_all_data.data.get.loadmanagement_prios == [{"type": "consumer", "id": 2}]
    mock_pub.pub.assert_called_once_with(
        "openWB/set/counter/get/loadmanagement_prios", [{"type": "consumer", "id": 2}])


def test_process_consumer_extra_meter_removes_linked_counter_from_hierarchy(monkeypatch: pytest.MonkeyPatch,
                                                                            mock_pub: Mock):
    subdata = SubData.__new__(SubData)
    subdata.event_subdata_initialized = Mock()
    subdata.event_subdata_initialized.is_set.return_value = True
    counter_all_data = CounterAll()
    counter_all_data.data.get.hierarchy = [{
        "id": 0,
        "type": "counter",
        "children": [
            {"id": 2, "type": "consumer", "children": []},
            {"id": 5, "type": "counter", "children": []},
        ],
    }]
    monkeypatch.setattr(SubData, "counter_all_data", counter_all_data)
    consumers = {"consumer2": Consumer(2)}
    msg = Mock(topic="openWB/consumer/2/extra_meter", payload=b"5")

    subdata.process_consumer_topic(Mock(), consumers, msg)

    assert consumers["consumer2"].data.extra_meter == 5
    assert counter_all_data.data.get.hierarchy == [{
        "id": 0,
        "type": "counter",
        "children": [{"id": 2, "type": "consumer", "children": []}],
    }]
    mock_pub.pub.assert_called_once_with("openWB/set/counter/get/hierarchy", counter_all_data.data.get.hierarchy)


@pytest.mark.parametrize("counter_exists", [True, False])
def test_process_consumer_extra_meter_adds_unlinked_counter_to_hierarchy(counter_exists: bool,
                                                                         monkeypatch: pytest.MonkeyPatch,
                                                                         mock_pub: Mock):
    subdata = SubData.__new__(SubData)
    subdata.event_subdata_initialized = Mock()
    subdata.event_subdata_initialized.is_set.return_value = True
    counter_all_data = CounterAll()
    counter_all_data.data.get.hierarchy = [{
        "id": 0,
        "type": "counter",
        "children": [{"id": 2, "type": "consumer", "children": []}],
    }]
    monkeypatch.setattr(SubData, "counter_all_data", counter_all_data)
    consumers = {"consumer2": Consumer(2)}
    consumers["consumer2"].data.extra_meter = 5
    msg = Mock(topic="openWB/consumer/2/extra_meter", payload=b"null")
    monkeypatch.setattr(SubData, "counter_data", {"counter5": Mock()} if counter_exists else {})

    subdata.process_consumer_topic(Mock(), consumers, msg)

    assert consumers["consumer2"].data.extra_meter is None
    assert counter_all_data.data.get.hierarchy == [{
        "id": 0,
        "type": "counter",
        "children": [
            {"id": 2, "type": "consumer", "children": []},
        ] + ([{"id": 5, "type": "counter", "children": []}] if counter_exists else []),
    }]
    if counter_exists:
        mock_pub.pub.assert_called_once_with("openWB/set/counter/get/hierarchy", counter_all_data.data.get.hierarchy)
    else:
        mock_pub.pub.assert_not_called()


@pytest.mark.parametrize("counter_exists", [True, False])
def test_process_consumer_extra_meter_switches_linked_counter_in_hierarchy(counter_exists: bool,
                                                                           monkeypatch: pytest.MonkeyPatch,
                                                                           mock_pub: Mock):
    subdata = SubData.__new__(SubData)
    subdata.event_subdata_initialized = Mock()
    subdata.event_subdata_initialized.is_set.return_value = True
    counter_all_data = CounterAll()
    counter_all_data.data.get.hierarchy = [{
        "id": 0,
        "type": "counter",
        "children": [
            {"id": 2, "type": "consumer", "children": []},
            {"id": 6, "type": "counter", "children": []},
        ],
    }]
    monkeypatch.setattr(SubData, "counter_all_data", counter_all_data)
    consumers = {"consumer2": Consumer(2)}
    consumers["consumer2"].data.extra_meter = 5
    msg = Mock(topic="openWB/consumer/2/extra_meter", payload=b"6")
    monkeypatch.setattr(SubData, "counter_data", {
        "counter6": Mock(), **({"counter5": Mock()} if counter_exists else {}),
    })

    subdata.process_consumer_topic(Mock(), consumers, msg)

    assert consumers["consumer2"].data.extra_meter == 6
    assert counter_all_data.data.get.hierarchy == [{
        "id": 0,
        "type": "counter",
        "children": [
            {"id": 2, "type": "consumer", "children": []},
        ] + ([{"id": 5, "type": "counter", "children": []}] if counter_exists else []),
    }]
    mock_pub.pub.assert_called_once_with("openWB/set/counter/get/hierarchy", counter_all_data.data.get.hierarchy)


def test_process_optional_topic_forecast_provider_none_clears_state(mock_pub):
    subdata = SubData.__new__(SubData)
    subdata.event_subdata_initialized = Mock()
    subdata.event_subdata_initialized.is_set.return_value = True
    var = Optional()
    var._forecast_module = Mock()
    var.data.forecast.configured = True
    var.data.forecast.provider = {"type": "forecast_solar"}
    var.data.forecast.get.values = {"1": 1.0}
    msg = Mock(topic="openWB/set/optional/forecast/provider", payload=json.dumps({"type": None}).encode())

    subdata.process_optional_topic(var, msg)

    assert var.forecast_module is None
    assert var.data.forecast.configured is False
    assert var.data.forecast.provider is None
    assert var.data.forecast.get.values == {}


@pytest.mark.parametrize("field", ["values", "today_values", "tomorrow_values", "daily_kwh"])
def test_process_optional_topic_forecast_get_dict_fields_store_whole_payload(field, mock_pub):
    subdata = SubData.__new__(SubData)
    subdata.event_subdata_initialized = Mock()
    subdata.event_subdata_initialized.is_set.return_value = True
    var = Optional()
    payload = {"1794500000": 1.5, "1794500900": 2.5}
    msg = Mock(topic=f"openWB/set/optional/forecast/get/{field}", payload=json.dumps(payload).encode())

    subdata.process_optional_topic(var, msg)

    assert getattr(var.data.forecast.get, field) == payload


def test_process_optional_topic_ep_module_update_completed_sets_event(mock_pub):
    subdata = SubData.__new__(SubData)
    subdata.event_module_update_completed = Event()
    var = Optional()
    msg = Mock(topic="openWB/optional/ep/module_update_completed", payload=json.dumps(True).encode())

    subdata.process_optional_topic(var, msg)

    assert subdata.event_module_update_completed.is_set()


def test_process_bat_topic_config_max_power_is_applied():
    subdata = SubData.__new__(SubData)
    var = {}
    msg = Mock(topic="openWB/bat/4/config/max_power", payload=b"6000")

    subdata.process_bat_topic(var, msg)

    assert var["bat4"].data.config.max_power == 6000
