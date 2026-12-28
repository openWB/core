import asyncio
from copy import deepcopy
from concurrent.futures import Future
from dataclasses import dataclass
import json
from threading import Event
from types import SimpleNamespace
from typing import List, Optional
from unittest.mock import AsyncMock, Mock
import pytest

from control import data
from control.chargelog import chargelog
from control.chargemode import Chargemode
from control.chargepoint.charging_type import ChargingType
from control.chargepoint.chargepoint import Chargepoint
from control.chargepoint.chargepoint_data import ProfileSwitch
from control.chargepoint.chargepoint_state import ChargepointState
from control.chargepoint.chargepoint_template import CpTemplate
from control import phase_switch
from helpermodules import timecheck
from helpermodules.setdata import SetData
from helpermodules.subdata import SubData
from control.counter import Counter
from control.ev.ev import Ev
from control.ocpp.ocpp_transaction_coordinator import TransactionCoordinator
from modules.common.configurable_vehicle import ConfigurableVehicle
from modules.vehicles.manual.config import ManualSoc
from modules.vehicles.manual.soc import create_vehicle as create_manual_vehicle
from modules.vehicles.tesla.config import TeslaSoc
from modules.vehicles.tesla.soc import create_vehicle as create_tesla_vehicle
from ocpp.v16.enums import ChargePointStatus


@pytest.fixture()
def mock_data() -> None:
    data.data_init(Mock())


@pytest.fixture()
def mixed_chargepoint(mock_data, monkeypatch, mock_pub):
    cp = Chargepoint(1, None)
    cp.chargepoint_module = Mock()
    cp.chargepoint_module.add_conversion_loss_to_current.side_effect = lambda current: current
    cp.template = CpTemplate()
    data.data.cp_data["cp1"] = cp
    cp.data.config.ocpp_chargebox_id = "box-1"
    cp.data.get.ocpp.connected = True
    data.data.optional_data.data.ocpp.config.active = True
    data.data.optional_data.data.rfid.active = True
    evs = data.data.ev_data
    evs.update(ev0=Ev(0), ev1=Ev(1), ev2=Ev(2), ev3=Ev(3))
    evs["ev1"].data.charge_without_ocpp = evs["ev3"].data.charge_without_ocpp = True
    evs["ev1"].data.tag_id = ["PRIVATE"]
    evs["ev2"].data.tag_id = ["COMPANY"]
    evs["ev3"].data.tag_id = ["OTHER-PRIVATE"]
    monkeypatch.setattr(cp, "_sync_ocpp_lifecycle", Mock())
    monkeypatch.setattr(cp, "_publish_ocpp_state", Mock())
    monkeypatch.setattr(data.data.ocpp_client, "request_start", Mock())
    monkeypatch.setattr(data.data.ocpp_client, "request_stop", Mock())
    monkeypatch.setattr(data.data.counter_all_data, "get_evu_counter", Mock())
    return cp, evs


@pytest.mark.parametrize("previous_vehicle_id, selected_profile, expected_profile", [
    ("COMPANY", 1, 1),  # Eine unveränderte ID überschreibt die manuelle Auswahl nicht.
    (None, 1, 1),  # Bei gleichzeitiger Änderung hat die manuelle Auswahl Vorrang.
    (None, None, 2),  # Ohne manuelle Änderung wird eine neue ID weiterhin zugeordnet.
])
def test_vehicle_selection_at_plugin(mixed_chargepoint, previous_vehicle_id, selected_profile, expected_profile):
    cp, evs = mixed_chargepoint
    cp.data.config.ocpp_chargebox_id = None
    cp.data.get.vehicle_id = previous_vehicle_id
    cp.update(evs)
    if previous_vehicle_id is not None:
        # Die manuelle Auswahl war schon in einem Zyklus vor dem Anstecken aktiv.
        cp.data.config.ev = selected_profile
        cp.update(evs)
    cp.remember_previous_values()
    if selected_profile is not None and previous_vehicle_id is None:
        cp.data.config.ev = selected_profile
    cp.data.get.plug_state = True
    cp.data.get.vehicle_id = "COMPANY"
    cp.update(evs)
    assert cp.data.config.ev == expected_profile
    assert cp.data.set.charging_ev_data.num == expected_profile

    background_cp = deepcopy(cp)
    # Die Hintergrundkopie erhält die Profil-ID, aber keinen lokalen Auswahlzustand.
    background_cp.data.set.last_automatic_ev = None
    background_cp.update_ev(evs)
    assert background_cp.data.config.ev == expected_profile
    assert background_cp.data.get.connected_vehicle.info.id == expected_profile


def test_preselected_private_vehicle_does_not_need_ocpp(mixed_chargepoint):
    cp, evs = mixed_chargepoint
    cp.data.config.ev = 1
    cp.data.get.plug_state = True
    cp.data.get.ocpp.connected = False
    cp.update(evs)
    assert cp.is_charging_possible() == (True, None)
    assert cp.data.set.charging_ev_data.num == 1
    data.data.ocpp_client.request_start.assert_not_called()


@pytest.mark.parametrize("final_ev", [1, 2, 3])
def test_local_profile_switch_uses_last_selection_after_vehicle_stops(
        mixed_chargepoint, monkeypatch, mock_pub, final_ev):
    cp, evs = mixed_chargepoint
    cp.data.config.ev = 1
    cp.data.get.plug_state = True
    cp.data.get.vehicle_id = "PRIVATE"
    cp.update(evs)
    assert cp.data.set.log.ev == -1
    cp.data.set.current = 12
    cp.remember_previous_values()
    assert cp.data.set.log.ev == 1
    cp.reset_log_data_chargemode_switch()
    cp.data.get.charge_state = True
    cp.data.get.power = 2700
    cp.data.get.imported = 13000
    log_data = cp.data.set.log
    log_data.timestamp_mode_switch = 10
    log_data.imported_at_mode_switch = 11000
    saved = []
    monkeypatch.setattr(chargelog, "save_data", lambda cp, ev: saved.append(
        (ev.num, cp.data.set.log.imported_since_mode_switch)))
    mock_pub.pub.reset_mock()

    cp.data.config.ev = 2
    cp.update(evs)
    assert cp.data.set.current == 0
    assert cp.data.set.profile_switch is not None
    cp.remember_previous_values()
    cp.data.config.ev = final_ev
    cp.update(evs)
    assert not saved
    data.data.ocpp_client.request_start.assert_not_called()
    assert not any(call.args[0].endswith("/force_soc_update") for call in mock_pub.pub.call_args_list)

    cp.data.get.charge_state = False
    cp.data.get.power = 0
    cp.update(evs)
    assert saved == [(1, 2000)]
    assert cp.data.set.log.imported_at_mode_switch == 13000
    assert cp.data.set.log.ev == -1
    assert cp.data.config.ev == final_ev
    cp.remember_previous_values()
    cp.update(evs)
    assert saved == [(1, 2000)]
    data.data.ocpp_client.request_start.assert_not_called()
    assert [call.args for call in mock_pub.pub.call_args_list if call.args[0].endswith("/force_soc_update")] == [
        (f"openWB/set/vehicle/{final_ev}/get/force_soc_update", True),
    ]
    if final_ev == 2:
        cutoff = cp.data.set.ocpp_rfid_since
        assert cp.is_charging_possible() == (False, "Keine Ladung: RFID zur OCPP-Freigabe erforderlich.")
        cp.data.get.rfid = "COMPANY"
        cp.data.get.rfid_timestamp = cutoff
        cp.update(evs)
        data.data.ocpp_client.request_start.assert_not_called()
        cp.data.get.rfid = "COMPANY"
        cp.data.get.rfid_timestamp = cutoff + 1
        cp.update(evs)
        data.data.ocpp_client.request_start.assert_called_once_with(
            chargebox_id="box-1", connector_id=1, id_tag="COMPANY", imported=13000,
        )
        assert cp.is_charging_possible()[0] is False
    else:
        assert cp.data.set.charging_ev_data.num == final_ev
        assert cp.is_charging_possible()[0] is True


def test_profile_switch_starts_new_log_when_previous_write_fails(mixed_chargepoint, monkeypatch, caplog):
    cp, evs = mixed_chargepoint
    cp.data.config.ev = 1
    cp.data.get.plug_state = True
    cp.update(evs)
    cp.remember_previous_values()
    cp.data.get.imported = 13000
    cp.data.set.log.ev = 1
    cp.data.set.log.timestamp_mode_switch = 10
    cp.data.set.log.imported_at_mode_switch = 11000
    write_entry = Mock(side_effect=OSError("No space left on device"))
    monkeypatch.setattr(chargelog, "write_new_entry", write_entry)
    monkeypatch.setattr(chargelog, "calc_energy_costs", Mock())

    cp.data.config.ev = 3
    cp.update(evs)

    write_entry.assert_called_once()
    assert write_entry.call_args.args[0]["vehicle"]["id"] == 1
    assert "No space left on device" in caplog.text
    assert cp.data.set.profile_switch is None
    assert cp.data.set.charging_ev_data.num == 3
    assert cp.is_charging_possible() == (True, None)
    assert cp.data.set.log.ev == -1
    assert cp.data.set.log.imported_at_mode_switch == cp.data.set.log.imported_at_plugtime == 13000


@pytest.mark.parametrize("stop_flag, reason", [("remote_stop", "Remote"), ("unlock_stop", "UnlockCommand")])
def test_profile_switch_requests_explicit_stop_only_once(mixed_chargepoint, stop_flag, reason):
    cp, evs = mixed_chargepoint
    cp.data.config.ev = 2
    cp.data.get.plug_state = True
    cp.data.get.imported = 16000
    ocpp = cp.data.get.ocpp
    ocpp.transaction_id = 42
    ocpp.tag_accepted = True
    cp.data.set.rfid = "COMPANY"
    cp.update(evs)
    cp.remember_previous_values()

    stop = data.data.ocpp_client.request_stop
    stop.return_value = Future()
    setattr(ocpp, stop_flag, True)
    cp.data.config.ev = 1
    cp.update(evs)
    assert cp.data.set.profile_switch is ProfileSwitch.WAITING_FOR_LOCAL_STOP

    # Der OCPP-Thread hat den Stopp im nächsten Regelzyklus noch nicht verarbeitet.
    cp.update(evs)
    stop.assert_called_once_with(chargebox_id="box-1", imported=16000, id_tag="COMPANY", reason=reason)
    assert cp.data.set.current == 0
    assert not cp.is_charging_possible()[0]


@pytest.mark.parametrize("server", ["offline", "waiting", "confirmed"])
def test_company_to_private_logs_local_meter_after_finalized_stop(mixed_chargepoint, monkeypatch, server):
    cp, evs = mixed_chargepoint
    cp.data.config.ev = 2
    cp.data.get.plug_state = True
    cp.data.get.vehicle_id = "COMPANY"
    ocpp = cp.data.get.ocpp
    ocpp.transaction_id = 42
    ocpp.tag_accepted = True
    cp.data.set.rfid = "COMPANY"
    cp.update(evs)
    assert cp.data.set.log.ev == 2
    cp.remember_previous_values()
    cp.data.set.current = 10
    cp.data.get.charge_state = True
    cp.data.get.power = 2100
    cp.data.get.imported = 16000.7
    cp.data.set.log.timestamp_mode_switch = 10
    cp.data.set.log.imported_at_mode_switch = 13000
    write_entry = Mock()
    monkeypatch.setattr(chargelog, "write_new_entry", write_entry)
    monkeypatch.setattr(chargelog, "calc_energy_costs", Mock())
    stop = data.data.ocpp_client.request_stop
    cp.data.config.ev = 1
    cp.update(evs)
    assert cp.data.set.current == 0
    assert cp.data.get.connected_vehicle.info.id == 1
    assert cp.data.set.log.ev == 2
    cp.remember_previous_values()
    stop.assert_not_called()
    cp.data.get.charge_state = False
    cp.data.get.power = 0
    cp.update(evs)
    stop.assert_called_once_with(chargebox_id="box-1", imported=16000.7, id_tag="", reason="Local")
    # Der OCPP-Thread kann erst nach dem nächsten Regelzyklus antworten.
    cp.update(evs)
    stop.assert_called_once()
    cp.data.config.ev = 3
    ocpp.connected = server != "offline"
    connection = SimpleNamespace(boot_accepted=True, cp=SimpleNamespace(
        _stop_transaction=AsyncMock(), openwb_cp=cp,
    ))

    def check_locally_finalized_stop():
        assert ocpp.transaction_id is None
        assert ocpp.pending_transactions[0]["finalized"] is True
        cp.update(evs)
        assert cp.data.set.profile_switch is None
        assert cp.data.set.charging_ev_data.num == 3
        assert cp.is_charging_possible()[0]
        assert cp._is_ocpp(vehicle=2)[0] is False

    async def confirm_stop(**kwargs):
        if server == "waiting":
            check_locally_finalized_stop()
        return SimpleNamespace()

    connection.cp._stop_transaction.side_effect = confirm_stop
    coordinator = TransactionCoordinator(ensure_connected=AsyncMock(
        return_value=connection if ocpp.connected else None,
    ))
    asyncio.run(coordinator.stop("box-1", 16000.7, reason="Local"))
    if server == "offline":
        check_locally_finalized_stop()
        cp.remember_previous_values()
        cp.data.get.imported = 19000
        cp.data.get.charge_state = True
        cp.data.get.power = 2200
        cp.update(evs)
        assert cp.is_charging_possible()[0]
        # Weder lokale Energie noch eine bestehende Verbindung reichen für einen neuen Start.
        ocpp.connected = True
        assert cp._is_ocpp(vehicle=2)[0] is False
        assert asyncio.run(coordinator._replay_persisted_stop_once("box-1", connection))
    elif server == "confirmed":
        cp.update(evs)

    connection.cp._stop_transaction.assert_awaited_once()
    assert connection.cp._stop_transaction.await_args.kwargs["meter_stop"] == 16000
    assert ocpp.pending_transactions == []
    stop.assert_called_once()
    write_entry.assert_called_once()
    entry = write_entry.call_args.args[0]
    assert entry["vehicle"]["id"] == 2
    assert entry["chargepoint"]["imported_at_end"] == 16000.7
    assert entry["data"]["imported_since_mode_switch"] == 3000.7
    assert cp.data.set.log.imported_at_plugtime == 16000.7
    assert cp.data.set.profile_switch is None
    assert cp.data.set.charging_ev_data.num == 3
    assert cp.data.set.rfid is None
    assert cp.is_charging_possible()[0]


@pytest.mark.parametrize("next_profile", [0, 1])
def test_company_switch_logs_before_confirmation(mixed_chargepoint, monkeypatch, next_profile):
    cp, evs = mixed_chargepoint
    cp.data.config.ev = 2
    cp.data.get.plug_state = True
    cp.data.get.imported = 16000
    ocpp = cp.data.get.ocpp
    ocpp.transaction_id = 42
    ocpp.tag_accepted = True
    cp.data.set.rfid = "COMPANY"
    cp.update(evs)
    cp.remember_previous_values()
    start = data.data.ocpp_client.request_start
    start.reset_mock()
    log_data = cp.data.set.log
    log_data.ev = 2
    log_data.timestamp_mode_switch = 10
    log_data.imported_at_mode_switch = log_data.imported_at_plugtime = 13000
    write_entry = Mock()
    monkeypatch.setattr(chargelog, "write_new_entry", write_entry)
    monkeypatch.setattr(chargelog, "calc_energy_costs", Mock())
    now = timecheck.create_timestamp()
    monkeypatch.setattr("control.chargepoint.chargepoint.create_timestamp", lambda: now + 2)

    cp.data.config.ev = 0  # Auch das Standardprofil rechnet über OCPP ab.
    cp.update(evs)
    data.data.ocpp_client.request_stop.assert_called_once()
    ocpp.transaction_id = None
    ocpp.tag_accepted = False
    ocpp.connected = False
    ocpp.authorization_flow_status = "stop_pending"
    ocpp.pending_transactions = [{"action": "stop", "transaction_id": 42, "imported": 16000,
                                  "timestamp": "2026-10-23T12:00:30Z", "finalized": True}]
    cp.update(evs)
    write_entry.assert_called_once()
    assert write_entry.call_args.args[0]["vehicle"]["id"] == 2
    assert cp.data.set.log.ev == -1
    assert cp.data.set.current == 0
    assert not cp.is_charging_possible()[0]

    cp.data.get.rfid = "COMPANY"
    cp.data.get.rfid_timestamp = now + 1
    cp.data.config.ev = next_profile
    cp.update(evs)
    start.assert_not_called()
    write_entry.assert_called_once()
    if next_profile == 1:
        assert cp.is_charging_possible()[0]
        assert cp.data.set.charging_ev_data.num == 1
        assert ocpp.pending_transactions
    else:
        ocpp.connected = True
        ocpp.pending_transactions = []
        ocpp.authorization_flow_status = None
        cp.update(evs)
        start.assert_not_called()
        cp.data.get.rfid = "COMPANY"
        cp.data.get.rfid_timestamp = now + 3
        cp.update(evs)
        start.assert_called_once()
        assert not cp.is_charging_possible()[0]
    write_entry.assert_called_once()


@pytest.mark.parametrize("scan_offset", [-1, 0, 1])
def test_company_switch_uses_scan_only_after_stop_confirmation(mixed_chargepoint, monkeypatch, scan_offset):
    cp, evs = mixed_chargepoint
    ocpp = cp.data.get.ocpp
    cp.data.config.ev = 2
    cp.data.get.plug_state = True
    ocpp.transaction_id = 42
    ocpp.tag_accepted = True
    cp.update(evs)
    cp.remember_previous_values()
    start = data.data.ocpp_client.request_start
    start.reset_mock()
    now = timecheck.create_timestamp()
    monkeypatch.setattr("control.chargepoint.chargepoint.create_timestamp", lambda: now - 2)
    cp.data.config.ev = 0
    cp.update(evs)
    ocpp.transaction_id = None
    ocpp.tag_accepted = False
    ocpp.pending_transactions = [{"action": "stop", "transaction_id": 42, "imported": 16000,
                                  "timestamp": "2026-10-23T12:00:30Z", "finalized": True}]
    cp.update(evs)
    assert cp.data.set.profile_switch is ProfileSwitch.WAITING_FOR_BACKEND

    monkeypatch.setattr("control.ocpp.ocpp_transaction_coordinator.create_timestamp", lambda: now)
    TransactionCoordinator._clear_pending_transactions(cp, 42)
    cp.data.get.rfid = "COMPANY"
    cp.data.get.rfid_timestamp = now + scan_offset
    monkeypatch.setattr("control.chargepoint.chargepoint.create_timestamp", lambda: now + 2)
    cp.update(evs)
    assert cp.data.set.ocpp_rfid_since == now
    cp.update(evs)
    if scan_offset > 0:
        start.assert_called_once_with(chargebox_id="box-1", connector_id=1, id_tag="COMPANY", imported=0)
    else:
        start.assert_not_called()
    assert not cp.is_charging_possible()[0]


@pytest.mark.parametrize("interruption", ["restart", "replug"])
def test_company_switch_requires_new_scan_after_interruption(mixed_chargepoint, monkeypatch, mock_pub, interruption):
    cp, evs = mixed_chargepoint
    ocpp = cp.data.get.ocpp
    cp.data.config.ev = 2
    cp.data.get.plug_state = True
    ocpp.transaction_id = 42
    ocpp.tag_accepted = True
    cp.update(evs)
    cp.remember_previous_values()
    start = data.data.ocpp_client.request_start
    start.reset_mock()
    now = timecheck.create_timestamp()
    monkeypatch.setattr("control.chargepoint.chargepoint.create_timestamp", lambda: now)
    cp.data.config.ev = 0
    cp.update(evs)
    topic = f"openWB/set/chargepoint/{cp.num}/set/ocpp_rfid_since"
    mock_pub.pub.assert_any_call(topic, now)

    ocpp.transaction_id = None
    ocpp.tag_accepted = False
    ocpp.pending_transactions = [{"action": "stop", "transaction_id": 42, "imported": 16000,
                                  "timestamp": "2026-10-23T12:00:30Z", "finalized": True}]
    cp.update(evs)
    if interruption == "restart":
        payload = next(call.args[1] for call in mock_pub.pub.call_args_list if call.args[0] == topic)
        models = {f"cp{cp.num}": SimpleNamespace(chargepoint=cp)}
        monkeypatch.setattr(SubData, "cp_data", models)
        SetData(Event(), Event(), Event(), Event()).process_chargepoint_topic(
            SimpleNamespace(topic=topic, payload=json.dumps(payload).encode()))
        retained_topic = topic.replace("openWB/set/", "openWB/", 1)
        mock_pub.pub.assert_any_call(retained_topic, now, retain=True)
        retained_payload = next(call.args[1] for call in mock_pub.pub.call_args_list
                                if call.args[0] == retained_topic)

        # Ladepunktzustand neu initialisieren; den Zeitstempel aus dem Broker übernehmen.
        cp.data.set = type(cp.data.set)(plug_state_prev=True)
        subscriber = object.__new__(SubData)
        subscriber.process_chargepoint_topic(
            models, SimpleNamespace(topic=retained_topic, payload=json.dumps(retained_payload).encode()))
        assert cp.data.set.ocpp_rfid_since == now
    else:
        cp.remember_previous_values()
        cp.data.get.plug_state = False
        cp.update(evs)
        cp.remember_previous_values()
        cp.data.get.plug_state = True
        assert cp.data.set.ocpp_rfid_since == now
    cp.data.get.vehicle_id = "COMPANY"
    cp.data.get.rfid = "COMPANY"
    cp.data.get.rfid_timestamp = now + 1
    cp.update(evs)
    start.assert_not_called()
    assert cp.data.set.rfid is None

    monkeypatch.setattr("control.ocpp.ocpp_transaction_coordinator.create_timestamp", lambda: now + 2)
    TransactionCoordinator._clear_pending_transactions(cp, 42)
    mock_pub.pub.assert_any_call(topic, now + 2)
    cp.update(evs)
    start.assert_not_called()
    assert cp.data.config.ev == 0

    cp.data.get.rfid = "COMPANY"
    cp.data.get.rfid_timestamp = now + 3
    cp.update(evs)
    start.assert_called_once_with(chargebox_id="box-1", connector_id=1, id_tag="COMPANY", imported=0)
    assert not cp.is_charging_possible()[0]
    assert cp.data.set.ocpp_rfid_since == now + 2

    ocpp.transaction_id = 43
    ocpp.transaction_id_tag = "COMPANY"
    ocpp.tag_accepted = True
    cp.update(evs)
    assert cp.data.set.ocpp_rfid_since is None


@pytest.mark.parametrize("existing_cutoff", [False, True])
def test_private_profile_switch_does_not_change_ocpp_rfid_cutoff(mixed_chargepoint, existing_cutoff):
    cp, evs = mixed_chargepoint
    cp.data.config.ev = 1
    cp.data.get.plug_state = True
    cp.data.get.ocpp.connected = False
    cp.update(evs)
    cp.data.set.current = 12
    cp.remember_previous_values()
    cutoff = timecheck.create_timestamp() if existing_cutoff else None
    cp.data.set.ocpp_rfid_since = cutoff
    # Ein Privatprofil darf einen Scan auch vor einer behaltenen OCPP-Zeitgrenze zuordnen.
    cp.data.get.rfid = "OTHER-PRIVATE"
    cp.data.get.rfid_timestamp = timecheck.create_timestamp() - 1
    cp.update(evs)
    cp.update(evs)
    assert cp.data.config.ev == 3
    assert cp.data.set.charging_ev_data.num == 3
    assert cp.is_charging_possible()[0]
    assert cp.data.set.ocpp_rfid_since == cutoff
    data.data.ocpp_client.request_start.assert_not_called()


def test_private_profile_can_replug_after_pending_stop_is_finalized(mixed_chargepoint):
    cp, evs = mixed_chargepoint
    cp.data.config.ev = 1
    ocpp = cp.data.get.ocpp
    ocpp.connected = False
    ocpp.pending_transactions = [{"action": "stop", "transaction_id": 42, "imported": 16000,
                                  "timestamp": "2026-10-23T12:00:30Z", "finalized": False}]
    cp.update(evs)
    cp.data.get.plug_state = True
    cp.update(evs)
    assert cp.is_charging_possible()[0] is False
    ocpp.pending_transactions[0]["finalized"] = True
    cp.update(evs)
    assert cp.data.set.charging_ev_data.num == 1
    assert cp.is_charging_possible()[0]
    # Ein finalisierter Stop hebt eine vom Backend gesetzte Sperre nicht auf.
    ocpp.remote_stop = True
    assert cp.is_charging_possible()[0] is False


@pytest.mark.parametrize("availability,controller_status,connector_status", [
    ([True, True], ChargePointStatus.available, ChargePointStatus.preparing),
    ([True, False], ChargePointStatus.available, ChargePointStatus.unavailable),
    ([False, True], ChargePointStatus.unavailable, ChargePointStatus.unavailable),
    ([False, False], ChargePointStatus.unavailable, ChargePointStatus.unavailable),
])
def test_ocpp_availability_status_and_permission(
    mock_data, monkeypatch, availability, controller_status, connector_status
):
    cp = Chargepoint(1, None)
    cp.data.config.ocpp_chargebox_id = "box-1"
    data.data.optional_data.data.ocpp.config.active = True
    cp.data.get.ocpp.connected = True
    cp.data.get.ocpp.tag_accepted = True
    cp.data.get.ocpp.availability = availability
    cp.data.get.plug_state = True
    assert cp.get_ocpp_status_connector_0() == controller_status
    assert cp.get_ocpp_status() == connector_status
    assert cp._is_ocpp()[0] is all(availability)
    notification = Mock()
    monkeypatch.setattr(data.data.ocpp_client, "status_notification", notification)
    cp.ocpp_send_status_notification()
    assert [request.kwargs["connector_id"] for request in notification.call_args_list] == [0, 1]
    assert [request.kwargs["status"] for request in notification.call_args_list] == [
        controller_status, connector_status]


@pytest.mark.parametrize("local_block,local_message", [
    (None, None),
    ("manual", "Keine Ladung, da der Ladepunkt gesperrt ist."),
    ("grid", "Ladepunkt gesperrt, da der Netzschutz aktiv ist."),
    ("unplugged", "Keine Ladung, da kein Auto angesteckt ist."),
    ("autolock", "Keine Ladung, da Sperren nach Uhrzeit aktiv ist."),
])
@pytest.mark.parametrize("ocpp_state,ocpp_message", [
    ("ready", None),
    ("disabled", None),
    ("disconnected", "Keine Ladung: Verbindung zum OCPP-Server fehlt."),
    ("unconfirmed", "Keine Ladung: Startbestätigung vom OCPP-Server fehlt. "
                    "Stecker abziehen und erneut verbinden."),
])
def test_charging_permission_combines_local_and_ocpp_messages(
    mock_data, monkeypatch, local_block, local_message, ocpp_state, ocpp_message
):
    cp = Chargepoint(1, None)
    cp.template = CpTemplate()
    cp.data.config.ocpp_chargebox_id = "box-1"
    cp.data.get.plug_state = local_block != "unplugged"
    cp.data.set.manual_lock = local_block == "manual"
    general = data.data.general_data.data
    general.grid_protection_configured = local_block == "grid"
    general.grid_protection_active = local_block == "grid"
    general.grid_protection_timestamp = None
    data.data.optional_data.data.rfid.active = False
    monkeypatch.setattr(cp.template, "is_locked_by_autolock", lambda _: local_block == "autolock")
    data.data.optional_data.data.ocpp.config.active = ocpp_state != "disabled"
    cp.data.get.ocpp.connected = ocpp_state != "disconnected"
    cp.data.get.ocpp.tag_accepted = True
    if ocpp_state == "unconfirmed":
        cp.data.get.ocpp.authorization_flow_status = "start_unconfirmed"

    possible, message = cp.is_charging_possible()

    assert possible is (local_block is None and ocpp_message is None)
    assert message == (" ".join(text for text in (local_message, ocpp_message) if text) or None)


@pytest.mark.parametrize("plugged,tag_source,expected", [
    (False, None, None),
    (False, "scan", None),
    (True, None, "Keine Ladung: RFID zur OCPP-Freigabe erforderlich."),
    (True, "scan", "Warte auf OCPP-Transaktionsfreigabe."),
    (True, "assigned", "Warte auf OCPP-Transaktionsfreigabe."),
    (True, "vehicle", "Warte auf OCPP-Transaktionsfreigabe."),
])
@pytest.mark.parametrize("flow_status", [None, "accepted"])
def test_ocpp_wait_message_preserves_charging_block(mock_data, plugged, tag_source, expected, flow_status):
    cp = Chargepoint(1, None)
    cp.template = CpTemplate()
    cp.data.config.ocpp_chargebox_id = "box-1"
    data.data.optional_data.data.ocpp.config.active = True
    cp.data.get.ocpp.connected = True
    cp.data.get.ocpp.authorization_flow_status = flow_status
    cp.data.get.plug_state = plugged
    if tag_source == "scan":
        cp.data.get.rfid = "TAG"
    elif tag_source == "assigned":
        cp.data.set.rfid = "TAG"
    elif tag_source == "vehicle":
        cp.data.get.vehicle_id = "TAG"

    assert cp._is_ocpp() == (False, expected)
    possible, message = cp.is_charging_possible()
    assert possible is False
    assert message == (expected if plugged else "Keine Ladung, da kein Auto angesteckt ist.")


@pytest.mark.parametrize("plugged", [False, True])
@pytest.mark.parametrize("flow_status,expected", [
    ("init", "RFID-Autorisierung am OCPP-Server läuft."),
    ("start_pending", "OCPP-Transaktionstart wird vorbereitet."),
    ("start_authorizing", "RFID-Autorisierung am OCPP-Server läuft."),
    ("start_starting", "RFID akzeptiert. OCPP-Transaktion wird gestartet."),
    ("start_rejected", "Keine Ladung: OCPP Authorisierung abgelehnt."),
    ("start_error", "Keine Ladung: Fehler beim OCPP-Transaktionstart."),
])
def test_ocpp_specific_message_takes_priority_over_wait_message(mock_data, plugged, flow_status, expected):
    cp = Chargepoint(1, None)
    cp.data.config.ocpp_chargebox_id = "box-1"
    data.data.optional_data.data.ocpp.config.active = True
    cp.data.get.ocpp.connected = True
    cp.data.get.ocpp.authorization_flow_status = flow_status
    cp.data.get.plug_state = plugged
    cp.data.get.rfid = "TAG"

    assert cp._is_ocpp() == (False, expected)


@pytest.mark.parametrize("stop_flag", ["remote_stop", "reset", "unlock_stop", "rfid_stop"])
@pytest.mark.parametrize("plugged,transaction_id,charging,current,expected", [
    (True, None, False, 0, ChargePointStatus.finishing),
    (False, None, False, 0, ChargePointStatus.available),
    (True, 42, True, 6, ChargePointStatus.charging),
    (True, 42, False, 0, ChargePointStatus.suspended_evse),
    (True, 42, False, 6, ChargePointStatus.suspended_ev),
    (True, None, True, 6, ChargePointStatus.preparing),
])
def test_ocpp_stop_status_requires_local_transaction_and_charging_to_end(
    stop_flag, plugged, transaction_id, charging, current, expected
):
    cp = Chargepoint(1, None)
    setattr(cp.data.get.ocpp, stop_flag, True)
    cp.data.get.ocpp.transaction_id = transaction_id
    cp.data.get.plug_state = plugged
    cp.data.get.charge_state = charging
    cp.data.set.current = current

    assert cp.get_ocpp_status() == expected


@pytest.mark.parametrize("availability", [[True, True], [True, False], [False, True], [False, False]])
@pytest.mark.parametrize("stop_flag", ["remote_stop", "reset", "unlock_stop", "rfid_stop"])
def test_ocpp_fault_has_priority_over_availability_and_stop_flags(availability, stop_flag):
    cp = Chargepoint(1, None)
    cp.data.get.fault_state = 2
    cp.data.get.ocpp.availability = availability
    setattr(cp.data.get.ocpp, stop_flag, True)

    assert cp.get_ocpp_status_connector_0() == ChargePointStatus.faulted
    assert cp.get_ocpp_status() == ChargePointStatus.faulted


@pytest.mark.parametrize("availability,plugged,transaction_id,charging,current,stop,expected", [
    ([True, True], False, None, False, 0, False, ChargePointStatus.available),
    ([True, True], True, None, False, 0, False, ChargePointStatus.preparing),
    ([True, True], True, 42, True, 6, False, ChargePointStatus.charging),
    ([True, True], True, 42, False, 0, False, ChargePointStatus.suspended_evse),
    ([True, True], True, 42, False, 6, False, ChargePointStatus.suspended_ev),
    ([True, True], True, None, False, 0, True, ChargePointStatus.finishing),
    ([True, False], True, None, False, 0, False, ChargePointStatus.unavailable),
    ([False, True], True, None, False, 0, False, ChargePointStatus.unavailable),
])
def test_ocpp_warning_preserves_operating_status(
    availability, plugged, transaction_id, charging, current, stop, expected
):
    cp = Chargepoint(1, None)
    cp.data.get.fault_state = 1
    cp.data.get.ocpp.availability = availability
    cp.data.get.plug_state = plugged
    cp.data.get.ocpp.transaction_id = transaction_id
    cp.data.get.charge_state = charging
    cp.data.set.current = current
    cp.data.get.ocpp.remote_stop = stop

    assert cp.get_ocpp_status() == expected
    assert cp.get_ocpp_status_connector_0() == (
        ChargePointStatus.available if availability[0] else ChargePointStatus.unavailable
    )


def test_ocpp_freshly_plugged_vehicle_without_transaction_is_preparing():
    cp = Chargepoint(1, None)
    cp.data.get.plug_state = True

    assert cp.get_ocpp_status() == ChargePointStatus.preparing


@pytest.mark.parametrize("phase_1, phases, expected_required_currents",
                         [
                             (0, 1, [6]*3),
                             (1, 1, [6, 0, 0]),
                             (2, 2, [0, 6, 6]),
                             (3, 2, [6, 0, 6]),
                             (3, 3, [6, 6, 6]),
                         ])
def test_get_raw_currents_left_min_current(phase_1: int, phases: int, expected_required_currents: List[float]):
    # setup
    cp = Chargepoint(0, None)
    cp.data.config.phase_1 = phase_1
    cp.data.control_parameter.phases = phases

    # evaluation
    cp.set_required_currents(6)

    # assertion
    assert cp.data.control_parameter.required_currents == expected_required_currents


@pytest.mark.parametrize("charge_state, phases_in_use, expected_required_currents",
                         [
                             pytest.param(True, 3, [16]*3, id="Umschaltung auf 1 Phase abgebrochen, lädt 3-phasig"),
                             pytest.param(True, 1, [16, 0, 0], id="lädt 1-phasig"),
                             pytest.param(False, 3, [16, 0, 0], id="lädt nicht"),
                         ])
def test_set_required_currents_phases_in_use(charge_state: bool,
                                             phases_in_use: int,
                                             expected_required_currents: List[float]):
    # setup
    cp = Chargepoint(0, None)
    cp.data.config.phase_1 = 1
    cp.data.control_parameter.phases = 1
    cp.data.get.charge_state = charge_state
    cp.data.get.phases_in_use = phases_in_use

    # execution
    cp.set_required_currents(16)

    # evaluation
    assert cp.data.control_parameter.required_currents == expected_required_currents


@pytest.mark.parametrize("required_current, phases, expected_required_current",
                         [
                             pytest.param(12, 1, 12, id="1-phasig, keine Überschreitung"),
                             pytest.param(17, 1, 16, id="1-phasig, Überschreitung des Maximalstroms"),
                             pytest.param(12, 3, 12, id="3-phasig, keine Überschreitung"),
                             pytest.param(21, 3, 20, id="1-phasig, Überschreitung des Maximalstroms"),
                             pytest.param(21, 2, 20, id="2-phasig, Überschreitung des Maximalstroms"),
                         ])
def test_check_min_max_current(required_current, phases, expected_required_current, monkeypatch):
    # setup
    cp = Chargepoint(0, None)
    cp.template = CpTemplate()
    cp.template.data.max_current_multi_phases = 20
    cp.template.data.max_current_single_phase = 16
    mock_ev_check_min_max_current = Mock(return_value=[required_current, None])
    monkeypatch.setattr(Ev, "check_min_max_current", mock_ev_check_min_max_current)
    # evaluation
    ret = cp.check_min_max_current(required_current, phases)

    # assertion
    assert ret == expected_required_current


@pytest.mark.parametrize("state_prev, expected_message_present",
                         [
                             pytest.param(ChargepointState.SWITCH_ON_DELAY, True,
                                          id="Ladestart nach Einschaltverzoegerung: CP-Unterbrechung noetig"),
                             pytest.param(ChargepointState.NO_CHARGING_ALLOWED, True,
                                          id="regulaerer Ladestart: CP-Unterbrechung noetig"),
                             pytest.param(ChargepointState.PERFORMING_PHASE_SWITCH, False,
                                          id="direkt nach Phasenumschaltung: keine zusaetzliche CP-Unterbrechung"),
                         ])
def test_initiate_control_pilot_interruption_uses_state_prev_not_state(state_prev, expected_message_present):
    """ WAIT_FOR_USING_PHASES wird nicht nur direkt nach einer echten Phasenumschaltung erreicht, sondern
    zB auch direkt nach Ablauf der Einschaltverzoegerung (siehe Discussion #3908, lackylacky) - dort war
    dann also nach jedem PV-Ladestart mit reiner Ein-Phasen-Ladung (kein hw_supports_phase_switch())
    dauerhaft keine Control-Pilot-Unterbrechung mehr moeglich. state_prev unterscheidet die beiden
    Faelle korrekt, state (aktuell WAIT_FOR_USING_PHASES in beiden Faellen) nicht. """
    # setup
    cp = Chargepoint(0, None)
    cp.chargepoint_module = Mock(interrupt_cp=Mock(), config=Mock(id=0))
    cp.data.set.charging_ev_data = Ev(0)
    cp.data.set.charging_ev_data.ev_template.data.control_pilot_interruption = True
    cp.data.set.charging_ev_data.ev_template.data.control_pilot_interruption_duration = 4
    cp.data.set.charging_ev_data.ev_template.data.control_pilot_interruption_retry_interval = 0
    cp.data.config.control_pilot_interruption_hw = True
    # state_prev ueber remember_previous_values() setzen statt direkt zuzuweisen
    cp.data.set.current = 0
    cp.data.control_parameter.state = state_prev
    cp.remember_previous_values()
    # aktueller Zyklus: Ladung startet
    cp.data.control_parameter.state = ChargepointState.WAIT_FOR_USING_PHASES
    cp.data.set.current = 6

    # evaluation
    cp.initiate_control_pilot_interruption()

    # assertion
    message_present = (cp.data.get.state_str is not None and
                       "Control-Pilot-Unterbrechung" in cp.data.get.state_str)
    assert message_present == expected_message_present


def test_initiate_control_pilot_interruption_skipped_when_phase_switch_pending():
    """ Kontaktoren stehen noch auf falscher Phasenzahl -> initiate_phase_switch() schaltet im selben
    Zyklus bereits CP um, keine zusaetzliche Unterbrechung noetig. """
    # setup
    cp = Chargepoint(0, None)
    cp.chargepoint_module = Mock(interrupt_cp=Mock(), config=Mock(id=0))
    cp.data.set.charging_ev_data = Ev(0)
    cp.data.set.charging_ev_data.ev_template.data.control_pilot_interruption = True
    cp.data.set.charging_ev_data.ev_template.data.control_pilot_interruption_duration = 4
    cp.data.set.charging_ev_data.ev_template.data.control_pilot_interruption_retry_interval = 0
    cp.data.config.control_pilot_interruption_hw = True
    cp.data.config.auto_phase_switch_hw = True
    cp.data.set.current = 0
    cp.data.control_parameter.state = ChargepointState.SWITCH_ON_DELAY
    cp.remember_previous_values()
    cp.data.control_parameter.state = ChargepointState.WAIT_FOR_USING_PHASES
    cp.data.set.current = 6
    # Kontaktoren (1p) weichen von der benoetigten Phasenzahl (3p) ab
    cp.data.set.phases_to_use = 3
    cp.data.control_parameter.phases = 1

    # evaluation
    cp.initiate_control_pilot_interruption()

    # assertion
    message_present = (cp.data.get.state_str is not None and
                       "Control-Pilot-Unterbrechung" in cp.data.get.state_str)
    assert message_present is False


def test_initiate_control_pilot_interruption_not_skipped_without_phase_switch_hw():
    """ Ohne Umschalt-Hardware kann eine "ausstehende" Umschaltung nie durchgefuehrt werden und damit auch
    nie CP umschalten - die Unterbrechung darf hier nicht blockiert werden (siehe Issue #4215). """
    # setup
    cp = Chargepoint(0, None)
    cp.chargepoint_module = Mock(interrupt_cp=Mock(), config=Mock(id=0))
    cp.data.set.charging_ev_data = Ev(0)
    cp.data.set.charging_ev_data.ev_template.data.control_pilot_interruption = True
    cp.data.set.charging_ev_data.ev_template.data.control_pilot_interruption_duration = 4
    cp.data.set.charging_ev_data.ev_template.data.control_pilot_interruption_retry_interval = 0
    cp.data.config.control_pilot_interruption_hw = True
    cp.data.config.auto_phase_switch_hw = False
    cp.data.set.current = 0
    cp.data.control_parameter.state = ChargepointState.NO_CHARGING_ALLOWED
    cp.remember_previous_values()
    cp.data.control_parameter.state = ChargepointState.WAIT_FOR_USING_PHASES
    cp.data.set.current = 6
    cp.data.set.phases_to_use = 3
    cp.data.control_parameter.phases = 1

    # evaluation
    cp.initiate_control_pilot_interruption()

    # assertion
    message_present = (cp.data.get.state_str is not None and
                       "Control-Pilot-Unterbrechung" in cp.data.get.state_str)
    assert message_present is True


@pytest.mark.parametrize("required_current, max_discharge_power, dc_max_current, expected_required_current",
                         [
                             pytest.param(-50, -30000, 25, -25,
                                          id="Entladung durch CP-Hardwaregrenze begrenzt"),
                             pytest.param(-10, -30000, 25, -10,
                                          id="Entladung innerhalb der CP-Hardwaregrenze"),
                         ])
def test_check_min_max_current_bidi_discharge_respects_cp_hardware_limit(
        required_current, max_discharge_power, dc_max_current, expected_required_current):
    """ Beim Entladen (BIDI_CHARGING, required_current < 0) muss die eigene Hardware-Stromgrenze des
    Ladepunkts (dc_max_current) genauso durchgesetzt werden wie beim Laden - vor diesem Fix wurde
    check_cp_max_current() im Entlade-Zweig gar nicht aufgerufen (siehe #3795). """
    # setup
    cp = Chargepoint(0, None)
    cp.template = CpTemplate()
    cp.template.data.charging_type = ChargingType.DC.value
    cp.template.data.dc_max_current = 120
    cp.template.data.dc_max_current = dc_max_current
    cp.data.control_parameter.submode = Chargemode.BIDI_CHARGING
    cp.data.get.max_discharge_power = max_discharge_power

    # evaluation
    ret = cp.check_min_max_current(required_current, 1)

    # assertion
    assert ret == expected_required_current


@dataclass
class Params:
    name: str
    state: ChargepointState = ChargepointState.CHARGING_ALLOWED
    set_current: float = 0
    set_current_prev: float = 0
    phases_to_use: int = 1
    phases_in_use: int = 1
    control_parameter_phases: int = 1
    charge_state: bool = True
    failed_phase_switches: int = 0
    retry_failed_phase_switches: bool = False
    phase_switch_required: bool = False


params = [
    # PV-Laden
    Params(
        name="Wartezeit",
        state=ChargepointState.SWITCH_ON_DELAY,
        charge_state=False,
        phase_switch_required=False
    ),
    Params(
        name="Einschalten nach Wartzeit, Umschaltung erforderlich",
        state=ChargepointState.WAIT_FOR_USING_PHASES,
        phases_to_use=3,
        phases_in_use=3,
        control_parameter_phases=1,
        set_current=6,
        charge_state=False,
        phase_switch_required=True
    ),
    Params(
        name="Einschalten nach Wartzeit, keine Umschaltung erforderlich",
        state=ChargepointState.WAIT_FOR_USING_PHASES,
        phases_to_use=3,
        phases_in_use=3,
        control_parameter_phases=3,
        set_current=6,
        charge_state=False,
        phase_switch_required=False
    ),
    Params(
        name="keine Umschaltung während Warten auf Phasennutzung",
        state=ChargepointState.WAIT_FOR_USING_PHASES,
        phases_to_use=1,
        phases_in_use=3,
        control_parameter_phases=1,
        set_current=6,
        set_current_prev=6,
        charge_state=True,
        phase_switch_required=False
    ),
    Params(
        name="Umschaltung, wenn sich während der Ladung die Phasenvorgabe ändert",
        state=ChargepointState.CHARGING_ALLOWED,
        phases_to_use=3,
        phases_in_use=3,
        control_parameter_phases=1,
        set_current=6,
        set_current_prev=6,
        charge_state=True,
        phase_switch_required=True
    ),
]


@pytest.mark.parametrize("params", params, ids=[p.name for p in params])
def test_is_phase_switch_required(params: Params):
    # setup
    cp = Chargepoint(0, None)
    cp.data.control_parameter.state = params.state
    cp.data.set.current = params.set_current
    cp.data.set.current_prev = params.set_current_prev
    cp.data.set.phases_to_use = params.phases_to_use
    cp.data.get.phases_in_use = params.phases_in_use
    cp.data.control_parameter.phases = params.control_parameter_phases
    cp.data.get.charge_state = params.charge_state
    cp.data.control_parameter.failed_phase_switches = params.failed_phase_switches
    data.data_init(Mock())
    data.data.general_data.data.chargemode_config.surplus.vehicle.retry_failed_phase_switches = (
        params.retry_failed_phase_switches
    )

    # evaluation
    ret = cp._is_phase_switch_required()

    # assertion
    assert ret == params.phase_switch_required


@pytest.mark.parametrize("actual_phases, expected_state, failed_switches", [
    (3, ChargepointState.CHARGING_ALLOWED, 0),
    (1, ChargepointState.PHASE_SWITCH_AWAITED, 1),
])
def test_phase_switch_waits_for_restart_before_checking_phases(
        mock_data, monkeypatch, caplog, actual_phases, expected_state, failed_switches):
    data.data.general_data.data.chargemode_config.surplus.vehicle.retry_failed_phase_switches = True
    cp = Chargepoint(0, None)
    cp.data.set.charging_ev_data = Ev(0)
    cp.data.set.charging_ev_data.ev_template.data.keep_charge_active_duration = 40
    cp.data.config.auto_phase_switch_hw = True
    cp.data.set.phases_to_use = 3
    cp.data.control_parameter.phases = 3
    cp.data.control_parameter.state = ChargepointState.WAIT_FOR_USING_PHASES
    cp.data.get.phases_in_use = 1
    cp.data.get.charge_state = False
    cp.data.set.current = 0
    cp.data.set.current_prev = 0
    cp.data.control_parameter.timestamp_charge_start = None
    monkeypatch.setattr(data.data.counter_all_data, "get_evu_counter", Mock(return_value=Counter(0)))
    monkeypatch.setattr(cp, "hw_supports_phase_switch", Mock(return_value=True))
    switch = Mock()
    monkeypatch.setattr(phase_switch, "thread_phase_switch", switch)
    now = 1000
    monkeypatch.setattr(timecheck, "create_timestamp", lambda: now)
    monkeypatch.setattr("control.load_protocol.create_timestamp", lambda: now)

    # Nach der Umschaltung ist noch kein Strom freigegeben. Automatisches PV-Laden
    # muss die drei Phasen beibehalten, statt wegen des Ladestopps auf eine zurückzufallen.
    cp.check_phase_switch_completed()
    cp.data.control_parameter.phases = cp.get_phases_by_selected_chargemode(0)
    cp.initiate_phase_switch()
    assert cp.data.control_parameter.phases == 3
    assert cp.data.control_parameter.state == ChargepointState.WAIT_FOR_USING_PHASES
    assert cp.data.control_parameter.failed_phase_switches == 0
    switch.assert_not_called()

    # Erst ab Stromfreigabe läuft die Wiederanlaufzeit, auch wenn das Auto noch nicht lädt.
    cp.data.set.current = 6
    cp.set_timestamp_charge_start()
    assert cp.data.control_parameter.timestamp_charge_start == now
    cp.remember_previous_values()
    now += 39
    cp.check_phase_switch_completed()
    assert cp.data.control_parameter.state == ChargepointState.WAIT_FOR_USING_PHASES

    now += 2
    cp.data.get.phases_in_use = actual_phases
    cp.data.get.charge_state = True
    cp.check_phase_switch_completed()
    assert cp.data.control_parameter.state == expected_state
    assert cp.data.control_parameter.failed_phase_switches == failed_switches
    assert not any(record.levelname == "ERROR" for record in caplog.records)


@pytest.mark.parametrize(
    "soc_module, reset_after_unplug, expected_calls, expected_pub_call",
    [
        pytest.param(None, None, 0, None, id="kein SoC-Modul"),
        pytest.param(create_manual_vehicle(ManualSoc(), 0), True, 1,
                     ("openWB/set/vehicle/0/soc_module/calculated_soc_state/manual_soc", 0),
                     id="manuelles SoC-Modul, Reset nach Abstecken"),
        pytest.param(create_manual_vehicle(ManualSoc(), 0), False, 0, None,
                     id="manuelles SoC-Modul, kein Reset nach Abstecken"),
        pytest.param(create_tesla_vehicle(TeslaSoc(), 0), None, 0, None, id="Tesla SoC-Modul"),
    ])
def test_process_charge_stop_reset_manual_soc(soc_module: Optional[ConfigurableVehicle],
                                              reset_after_unplug: Optional[bool],
                                              expected_calls: int,
                                              expected_pub_call: Optional[tuple],
                                              mock_pub: Mock, mock_data, monkeypatch):
    # setup
    cp = Chargepoint(0, None)
    cp.template = CpTemplate()
    cp.data.config.ev = 0
    cp.data.set.plug_state_prev = True
    ev = Ev(0)
    ev.soc_module = soc_module
    if soc_module and soc_module.vehicle_config.type == "manual":
        ev.soc_module.vehicle_config.configuration.reset_after_unplug = reset_after_unplug
    cp.data.set.charging_ev_data = ev
    data.data.ev_data["ev0"] = ev
    monkeypatch.setattr(chargelog, "save_and_reset_data", Mock())
    monkeypatch.setattr(data.data.counter_all_data, "get_evu_counter", Mock(
        return_value=Mock(spec=Counter, reset_switch_on_off=Mock())))

    # execution
    cp._process_charge_stop()

    # evaluation
    assert len(mock_pub.method_calls) - 1 == expected_calls
    if expected_calls > 0:
        assert mock_pub.method_calls[1].args == expected_pub_call


@pytest.mark.parametrize("cp_dc_max_current, ev_dc_max_current, expected", [
    pytest.param(435, 150, 150, id="vehicle_limits"),
    pytest.param(100, 150, 100, id="charge_point_limits"),
])
def test_pub_connected_vehicle_publishes_charging_type_dc_max_current_and_bidi(
        mock_data, cp_dc_max_current, ev_dc_max_current, expected):
    """Benutzer, die nur einen Ladepunkt bedienen dürfen, dürfen die Templates nicht lesen.
    dc_max_current ist das Minimum aus Ladepunkt- und Fahrzeug-Profil, wie es die Regelung anwendet."""
    cp = Chargepoint(1, None)
    cp.template = CpTemplate()
    cp.template.data.charging_type = ChargingType.DC.value
    cp.template.data.dc_max_current = cp_dc_max_current
    cp.data.set.charge_template = Mock()
    cp.data.set.charge_template.data.chargemode.selected = Chargemode.INSTANT_CHARGING
    ev = Ev(3)
    ev.ev_template.data.dc_max_current = ev_dc_max_current
    ev.ev_template.data.bidi = True

    cp._pub_connected_vehicle(ev)

    config = cp.data.get.connected_vehicle.config
    assert (config.charging_type, config.dc_max_current, config.bidi) == (ChargingType.DC.value, expected, True)
