import struct
import threading
from types import SimpleNamespace

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion
import pytest
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.reasoncodes import ReasonCode

from src.authenticator import Authenticator
from src.broker_access import BrokerAccess, Principal, UserSession, _new_client
from src.parameter_handler import ParameterHandler, ReadView, dispatch_read


class FakeDaemon:
    def __init__(self):
        self.raw_value_cache = {
            "openWB/chargepoint/1/get/power": 1000,
            "openWB/chargepoint/1/control_parameter/limit": {"message": "x", "limiting_value": "y"},
            "openWB/io/states/0/get/digital_input": {"DI1": True},
        }
        self.payload_text_cache = {"openWB/chargepoint/1/get/soc_timestamp": "null",
                                   "openWB/chargepoint/1/get/rfid": "null"}
        self.charge_template_cache = {}
        self.lowest_ids = {'chargepoint': 1, 'io': 0}
        self.all_ids = {'chargepoint': {1}, 'io': {0}}
        self.total_sums = {'chargepoint': {'power': 1000.0}}
        self.user_management_active = True

    @staticmethod
    def _normalize_io_output_type(output_type):
        return None

    def _get_io_output_map(self, io_id, output_type):
        raise AssertionError("the view must serve this itself")


def test_read_view_records_only_cached_topics_that_were_read():
    view = ReadView(FakeDaemon())

    result, _ = dispatch_read(ParameterHandler(view), {'get_chargepoint_power': '1'}, {}, False)

    assert result == {'chargepoint_1': {'power': 1000.0}}
    assert view.topics == {"openWB/chargepoint/1/get/power"}


def test_read_view_hands_raw_mqtt_texts_on_like_php_and_records_their_topics():
    daemon = FakeDaemon()
    daemon.raw_value_cache["openWB/chargepoint/1/get/soc_timestamp"] = None
    daemon.raw_value_cache["openWB/chargepoint/1/get/rfid"] = None
    view = ReadView(daemon)

    everything, _ = dispatch_read(ParameterHandler(view), {'get_chargepoint_all': '1'}, {}, False)
    single, _ = dispatch_read(ParameterHandler(view), {'get_chargepoint_rfid': '1'}, {}, False)

    assert everything['chargepoint_1']['soc_timestamp'] == "null" and everything['chargepoint_1']['rfid'] == "null"
    assert single == {'chargepoint_1': {'rfid': "null"}}
    assert "openWB/chargepoint/1/get/soc_timestamp" in view.topics


def test_read_view_records_io_input_and_limit():
    view = ReadView(FakeDaemon())

    dispatch_read(ParameterHandler(view), {'get_io_input_all': 'auto', 'get_chargepoint_limit': '1'}, {}, False)

    assert view.topics == {"openWB/io/states/0/get/digital_input", "openWB/chargepoint/1/control_parameter/limit"}


def test_read_view_records_every_contributing_topic_of_a_total():
    daemon = FakeDaemon()
    daemon.raw_value_cache["openWB/chargepoint/2/get/power"] = 5
    view = ReadView(daemon)

    dispatch_read(ParameterHandler(view), {'get_chargepoint_power': 'total'}, {}, False)

    assert view.topics == set()
    assert view.alternatives == [("openWB/chargepoint/get/power",
                                  {"openWB/chargepoint/1/get/power", "openWB/chargepoint/2/get/power"})]


def test_total_is_readable_with_the_sum_role_or_with_all_single_roles():
    daemon = FakeDaemon()
    daemon.raw_value_cache["openWB/chargepoint/2/get/power"] = 5
    daemon.raw_value_cache["openWB/chargepoint/get/power"] = 1005
    view = ReadView(daemon)
    dispatch_read(ParameterHandler(view), {'get_chargepoint_power': 'total'}, {}, False)
    single = {"openWB/chargepoint/1/get/power", "openWB/chargepoint/2/get/power"}

    assert view.blocking_topics(single) == []  # sum role only
    assert view.blocking_topics({"openWB/chargepoint/get/power"}) == []  # all single roles
    assert view.blocking_topics({"openWB/chargepoint/get/power", "openWB/chargepoint/2/get/power"}) == [
        "openWB/chargepoint/get/power"]


def test_broker_user_keeps_broker_permissions():
    auth = Authenticator(lambda u, p: (u, p) == ('bob', 'x'))

    assert auth.authenticate({'username': 'bob', 'password': 'x'}) == Principal(username='bob', password='x')


def test_wrong_credentials_are_not_downgraded_to_anonymous():
    auth = Authenticator(lambda u, p: u == '')

    assert auth.authenticate({'username': 'bob', 'password': 'wrong'}) is None


def test_no_credentials_is_anonymous_if_the_broker_allows_it():
    assert Authenticator(lambda u, p: True).authenticate({}) == Principal()
    assert Authenticator(lambda u, p: False).authenticate({}) is None


def test_tokens_headers_and_https_hints_do_not_authenticate_anybody():
    auth = Authenticator(lambda u, p: (u, p) == ('', '') and False)

    assert auth.authenticate({'token': 'secret'}) is None
    assert auth.authenticate({'username': 'only-a-name'}) is None


class FakeProbeClient:
    """Delivers the retained messages of `visible` right after the subscription."""
    visible = set()
    connects = 0

    def __init__(self, protocol=None):
        self.on_connect = None
        self.on_message = None

    def tls_set(self, **kwargs):
        pass

    def tls_insecure_set(self, value):
        pass

    def username_pw_set(self, username, password):
        pass

    def connect(self, host, port, keepalive=60):
        FakeProbeClient.connects += 1

    def loop_start(self):
        self.on_connect(self, None, {}, ReasonCode(PacketTypes.CONNACK, identifier=0), None)

    def subscribe(self, topics):
        for topic, _ in topics:
            if topic in FakeProbeClient.visible:
                self.on_message(self, None, SimpleNamespace(topic=topic))

    def disconnect(self):
        pass

    def loop_stop(self):
        pass


def make_access():
    FakeProbeClient.connects = 0
    return BrokerAccess(timeout=0.05, read_timeout=0.05, client_factory=FakeProbeClient)


def test_read_is_denied_for_topics_the_broker_does_not_deliver():
    FakeProbeClient.visible = {"a"}
    access = make_access()

    assert access.denied_topics(Principal(username='u', password='p'), ["a", "b"]) == ["b"]
    assert access.denied_topics(Principal(username='u', password='p'), ["a"]) == []


def test_read_result_is_cached_per_credentials():
    FakeProbeClient.visible = {"a"}
    access = make_access()
    good = Principal(username='u', password='p')

    access.denied_topics(good, ["a"])
    access.denied_topics(good, ["a"])
    assert FakeProbeClient.connects == 1

    FakeProbeClient.visible = set()
    # a different password must not reuse the cached result of the correct one
    assert access.denied_topics(Principal(username='u', password='other'), ["a"]) == ["a"]


@pytest.mark.parametrize("protocol", [mqtt.MQTTv311, mqtt.MQTTv5])
def test_default_client_uses_the_current_callback_api(protocol):
    client = _new_client(protocol=protocol)

    assert client._callback_api_version == CallbackAPIVersion.VERSION2
    assert client._protocol == protocol


def test_puback_reason_code_reaches_the_session_from_paho():
    client = _new_client(protocol=mqtt.MQTTv5)
    session = UserSession(client, 1)
    client._out_messages[7] = mqtt.MQTTMessage(7, b"openWB/set/x")
    client._in_packet = {'packet': struct.pack("!HB", 7, 0x87), 'remaining_length': 3}

    client._handle_pubackcomp("PUBACK")

    assert session._puback_reasons == {7: 0x87}


def make_session(info_rc=mqtt.MQTT_ERR_SUCCESS, mid=3, timeout=1, on_publish=None):
    """Session on a client whose publish() hands out `mid` and lets `on_publish(session)` answer."""
    client = SimpleNamespace(disconnect=lambda: None, loop_stop=lambda: None)
    session = UserSession(client, timeout)

    def publish(*args, **kwargs):
        info = SimpleNamespace(mid=mid, rc=info_rc)
        if on_publish:
            on_publish(session, client)
        return info

    client.publish = publish
    return session


def puback(session, client, mid, identifier):
    session._on_publish(client, None, mid, ReasonCode(PacketTypes.PUBACK, identifier=identifier), None)


def test_publish_raises_permission_error_if_refused():
    session = make_session(on_publish=lambda s, c: puback(s, c, 3, 0x87))

    with pytest.raises(PermissionError):
        session.publish("openWB/set/x", "1")


def test_publish_of_a_permitted_topic_succeeds():
    session = make_session(on_publish=lambda s, c: puback(s, c, 3, 0))

    session.publish("openWB/set/x", "1")

    assert session._puback_reasons == {}


def test_refusal_arriving_after_publish_returned_is_still_seen():
    """The PUBACK callback runs on paho's network thread, later than publish() returns."""
    def answer_later(session, client):
        threading.Timer(0.05, puback, args=(session, client, 3, 0x87)).start()

    session = make_session(on_publish=answer_later)

    with pytest.raises(PermissionError):
        session.publish("openWB/set/x", "1")


def test_publish_without_puback_times_out():
    session = make_session(timeout=0.05)

    with pytest.raises(TimeoutError):
        session.publish("openWB/set/x", "1")


def test_publish_on_a_lost_connection_fails():
    session = make_session(info_rc=mqtt.MQTT_ERR_NO_CONN)

    with pytest.raises(ConnectionError):
        session.publish("openWB/set/x", "1")


def test_default_factory_of_broker_access_creates_current_callback_api_clients(monkeypatch):
    monkeypatch.setattr(mqtt.Client, "connect", lambda self, *args, **kwargs: None)
    monkeypatch.setattr(mqtt.Client, "loop_start", lambda self: None)
    access = BrokerAccess(use_tls=False)

    client, _, _ = access._connect(mqtt.MQTTv5, Principal())

    assert client._callback_api_version == CallbackAPIVersion.VERSION2
    assert client._protocol == mqtt.MQTTv5
