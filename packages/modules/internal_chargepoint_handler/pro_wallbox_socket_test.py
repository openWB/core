import json
from threading import Event
from types import SimpleNamespace
from urllib.parse import parse_qs
from unittest.mock import Mock

import pytest
import requests_mock

from control import data
from helpermodules import timecheck
from modules.chargepoints.internal_openwb.config import InternalChargepointMode
from modules.common.fault_state_level import FaultStateLevel
from modules.common.store import _wallbox_socket
from modules.consumers.openwb.wallbox_socket import consumer as consumer_module
from modules.consumers.openwb.wallbox_socket.config import WallboxSocket as ConsumerConfig, WallboxSocketConfiguration
from modules.internal_chargepoint_handler import internal_chargepoint_handler as handler_module
from modules.internal_chargepoint_handler.internal_chargepoint_handler_config import (
    GlobalHandlerData, InternalChargepoint)
from modules.internal_chargepoint_handler.wallbox_socket_config import WallboxSocket


URL = "http://192.168.192.50/socket.php"


def socket_status(available: bool = True) -> dict:
    return {"socket_available": available, "socket_switch_on": False, "socket_is_on": True,
            "power": 224.5, "current": 1, "voltage": 224.5, "energy": 9}


@pytest.fixture
def setup_handler(monkeypatch):
    monkeypatch.setattr(handler_module.InternalChargepointHandler, "init_gpio", Mock())
    monkeypatch.setattr(handler_module, "HandlerChargepoint", Mock())
    monkeypatch.setattr(handler_module, "get_modbus_client", Mock(side_effect=AssertionError("No Modbus on Pro+")))
    return GlobalHandlerData(heartbeat=timecheck.create_timestamp(), parent_ip="localhost")


def create_handler(global_data: GlobalHandlerData) -> handler_module.InternalChargepointHandler:
    return handler_module.InternalChargepointHandler(
        InternalChargepointMode.PRO_PLUS, global_data, InternalChargepoint(), 1,
        None, None, WallboxSocket(), Event(), Event())


@pytest.mark.parametrize("secondary", [False, True])
def test_internal_handler_publishes_socket_and_consumer_uses_mqtt(
        setup_handler, secondary, monkeypatch, mock_pub):
    topics = {}
    monkeypatch.setattr(_wallbox_socket, "pub_to_broker", lambda topic, value, *args: topics.update({
        topic.replace("openWB/set/", "openWB/", 1): value}))
    with requests_mock.Mocker() as http:
        http.get(URL, json=socket_status())
        http.post(URL, text="OK")
        handler = create_handler(setup_handler)
        assert handler.wallbox_socket is not None
        socket_data = WallboxSocket().data
        socket_data.set_state = True
        socket_data.last_tag = "001234"
        assert handler.wallbox_socket.update(setup_handler, socket_data)
        mock_pub.pub.assert_any_call("openWB/internal_socket/data/detected", True)
        assert topics["openWB/internal_socket/get/power"] == 224.5
        assert topics["openWB/internal_socket/get/imported"] == 9
        assert topics["openWB/internal_socket/get/state"] is True
        assert topics["openWB/internal_socket/get/rfid"] == "001234"

        host = "192.168.1.50" if secondary else "localhost"
        data.data_init(Mock())
        cp_config = SimpleNamespace(type="external_openwb" if secondary else "internal_openwb",
                                    configuration=SimpleNamespace(ip_address=host, mode="pro_plus"))
        monkeypatch.setattr(data.data, "cp_data", {
            "cp4": SimpleNamespace(chargepoint_module=SimpleNamespace(config=cp_config))})

        def broker_factory(name, on_connect, on_message, **kwargs):
            assert kwargs == {"host": host, "port": 1883 if secondary else 1886}

            def receive(timeout):
                for topic, value in topics.items():
                    on_message(None, None, SimpleNamespace(topic=topic, payload=json.dumps(value).encode()))
            return Mock(start_finite_loop=receive)

        def publish_command(topic, value, hostname):
            assert hostname == host
            if topic.endswith("set_state"):
                socket_data.set_state = value
            elif topic.endswith("last_tag"):
                socket_data.last_tag = value

        monkeypatch.setattr(consumer_module, "BrokerClient", broker_factory)
        monkeypatch.setattr(consumer_module, "pub_single", publish_command)
        consumer = consumer_module.create_consumer(
            ConsumerConfig(id=5, configuration=WallboxSocketConfiguration(chargepoint_id=4)))
        request_count = len(http.request_history)
        state = consumer.module_updater()
        assert state.power == 224.5
        assert state.state is True
        assert state.rfid == "001234"
        consumer.module_switch_off()
        consumer.module_clear_rfid()
        assert len(http.request_history) == request_count
        assert handler.wallbox_socket.update(setup_handler, socket_data)
        assert topics["openWB/internal_socket/get/rfid"] is None
        assert [parse_qs(request.text) for request in http.request_history if request.method == "POST"] == [
            {"socket_switch_on": ["0"]}]


@pytest.mark.parametrize("available", [False, True])
def test_detection_is_independent_of_modbus_and_previous_detected_flag(setup_handler, available, mock_pub):
    with requests_mock.Mocker() as http:
        http.get(URL, json=socket_status(available))
        handler = create_handler(setup_handler)
        handler.wallbox_socket.module.get_values()
    assert handler.wallbox_socket.module.available is available
    assert handler.cp0 is not None
    mock_pub.pub.assert_any_call("openWB/internal_socket/data/detected", available)


def test_heartbeat_and_fault_state_force_socket_off(setup_handler):
    with requests_mock.Mocker() as http:
        http.get(URL, json=socket_status())
        http.post(URL, text="OK")
        handler = create_handler(setup_handler)
        socket_data = WallboxSocket().data
        socket_data.set_state = True
        expired = GlobalHandlerData(heartbeat=setup_handler.heartbeat - 81)
        assert handler.wallbox_socket.update(expired, socket_data)
        handler.wallbox_socket.module.fault_state.fault_state = FaultStateLevel.ERROR
        handler.wallbox_socket.module.set_state(True)
        assert [parse_qs(request.text) for request in http.request_history if request.method == "POST"] == [
            {"socket_switch_on": ["0"]}]


def test_expired_heartbeat_switches_off_even_after_read_error_timeout(setup_handler):
    with requests_mock.Mocker() as http:
        http.get(URL, status_code=503)
        http.post(URL, text="OK")
        handler = create_handler(setup_handler).wallbox_socket
        handler.module.client_error_context.error_timestamp = timecheck.create_timestamp() - 71
        expired = GlobalHandlerData(heartbeat=setup_handler.heartbeat - 81)
        socket_data = WallboxSocket().data
        socket_data.set_state = True

        assert not handler.update(expired, socket_data)
        assert [parse_qs(request.text) for request in http.request_history if request.method == "POST"] == [
            {"socket_switch_on": ["0"]}]

        http.get(URL, json=socket_status())
        assert handler.update(expired, socket_data)


def test_unknown_availability_does_not_block_requested_switch_on(setup_handler):
    with requests_mock.Mocker() as http:
        http.get(URL, status_code=503)
        http.post(URL, text="OK")
        handler = create_handler(setup_handler).wallbox_socket
        socket_data = WallboxSocket().data
        socket_data.set_state = True

        assert handler.update(setup_handler, socket_data)
        assert [parse_qs(request.text) for request in http.request_history if request.method == "POST"] == [
            {"socket_switch_on": ["1"]}]


def test_switch_only_when_needed_and_retry_failed_command(setup_handler):
    with requests_mock.Mocker() as http:
        status = socket_status()
        http.get(URL, json=status)
        http.post(URL, [{"status_code": 503}, {"text": "OK"}])
        handler = create_handler(setup_handler).wallbox_socket
        socket_data = WallboxSocket().data
        socket_data.set_state = True
        assert handler.update(setup_handler, socket_data)
        assert not [r for r in http.request_history if r.method == "POST"]

        socket_data.set_state = False
        assert handler.update(setup_handler, socket_data)
        assert handler.update(setup_handler, socket_data)
        assert len([r for r in http.request_history if r.method == "POST"]) == 2

        status["socket_is_on"] = False
        http.get(URL, json=status)
        assert handler.update(setup_handler, socket_data)
        assert len([r for r in http.request_history if r.method == "POST"]) == 2

        status["socket_is_on"] = True
        http.get(URL, json=status)
        assert handler.update(setup_handler, socket_data)
        assert len([r for r in http.request_history if r.method == "POST"]) == 3


def test_api_unreachable_during_start_recovers_without_handler_recreation(setup_handler, mock_pub):
    with requests_mock.Mocker() as http:
        http.get(URL, status_code=503)
        handler = create_handler(setup_handler)
        assert handler.cp0 is not None
        assert handler.wallbox_socket.module.get_values().power == 0
        assert handler.wallbox_socket.module.client_error_context.error_timestamp is not None
        http.get(URL, json=socket_status())
        assert handler.wallbox_socket.module.get_values().power == 224.5
        mock_pub.pub.assert_any_call("openWB/internal_socket/data/detected", True)


def test_socket_read_error_uses_existing_timer_and_recovers(setup_handler):
    with requests_mock.Mocker() as http:
        http.get(URL, json=socket_status())
        module = create_handler(setup_handler).wallbox_socket.module
        assert module.get_values("123").power == 224.5
        http.get(URL, status_code=503)
        assert module.get_values("123").power == 224.5
        assert module.client_error_context.error_timestamp is not None
        module.client_error_context.error_timestamp = timecheck.create_timestamp() - 61
        state = module.get_values("123")
        assert state.power == 0
        assert state.state is False
        assert state.imported == 9

        http.get(URL, json=socket_status())
        assert module.get_values(None).power == 224.5
        assert module.old_wallbox_socket_state.rfid is None
        assert module.client_error_context.error_timestamp is None
