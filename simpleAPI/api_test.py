import importlib
import logging
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from src.parameter_handler import ParameterHandler, dispatch_read, READ_DISPATCH, READ_PARAMETER_ORDER


@pytest.fixture(scope="module")
def simpleapi():
    with patch("logging.handlers.RotatingFileHandler", lambda *args, **kwargs: logging.NullHandler()):
        return importlib.import_module("simpleapi")


class FakeDaemon:
    def __init__(self):
        self.raw_value_cache = {
            "openWB/counter/set/home_consumption": 850.5,
            "openWB/counter/set/daily_yield_home_consumption": 4200,
            "openWB/counter/set/imported_home_consumption": 123456.7,
            "openWB/consumer/6/get/temperatures": [45.5, None, 20],
            "openWB/consumer/6/get/set_power": 1500,
            "openWB/consumer/6/get/state": True,
            "openWB/consumer/6/get/plug_state": False,
            "openWB/consumer/6/get/rfid": "tag1",
            "openWB/consumer/6/get/rfid_timestamp": 1700000000,
            "openWB/bat/2/get/state_str": "Steuerung aktiv",
            "openWB/bat/2/get/max_charge_power": 5000,
            "openWB/bat/2/get/max_discharge_power": 4000,
            "openWB/counter/15/get/local_power": 321.0,
            "openWB/consumer/6/module": {"type": "heater"},
            "openWB/bat/2/get/imported": 10.0,
            "openWB/counter/15/get/imported": 5.0,
        }
        self.primary_ids = {}
        self.charge_template_cache = {}
        self.lowest_ids = {'consumer': 6, 'bat': 2, 'counter': 15}
        self.all_ids = {}
        self.total_sums = {}


def read(params):
    result, _ = dispatch_read(ParameterHandler(FakeDaemon()), params, {}, False)
    return result


def test_home_consumption_ignores_the_id_and_is_not_mistaken_for_an_io_parameter():
    assert read({'get_home_consumption': 'auto'}) == {
        'home_consumption': {'power': 850.5, 'daily_imported': 4200.0, 'imported': 123456.7}}


def test_consumer_values():
    result = read({'get_consumer_all': 'auto'})['consumer_6']

    assert result['temperatures'] == [45.5, None, 20.0]
    assert (result['set_power'], result['state'], result['plug_state']) == (1500.0, True, False)
    assert (result['rfid'], result['rfid_timestamp']) == ('tag1', 1700000000)
    assert read({'get_consumer_temperatures': '6'}) == {'consumer_6': {'temperatures': [45.5, None, 20.0]}}
    assert read({'get_consumer_set_power': '7'}) == {'consumer_7': {'set_power': None}}


def test_battery_and_counter_values():
    assert read({'get_battery_state_str': 'auto'}) == {'battery_2': {'state_str': 'Steuerung aktiv'}}
    battery = read({'get_battery': 'auto'})['battery_2']
    assert (battery['max_charge_power'], battery['max_discharge_power']) == (5000.0, 4000.0)
    assert read({'get_counter_local_power': 'auto'}) == {'counter_15': {'local_power': 321.0}}
    assert read({'get_counter': 'auto'})['counter_15']['local_power'] == 321.0


def test_every_whitelisted_parameter_has_a_handler():
    assert [p for p in READ_PARAMETER_ORDER if p not in READ_DISPATCH] == []


def make_daemon(simpleapi):
    daemon = simpleapi.SimpleMQTTDaemon.__new__(simpleapi.SimpleMQTTDaemon)
    daemon.lowest_ids, daemon.all_ids, daemon.primary_ids = {}, {}, {}
    daemon.raw_value_cache = {}
    daemon.published = []
    daemon._transform_and_publish = lambda topic, value: daemon.published.append(topic)
    return daemon


def test_grid_counter_is_the_primary_counter_even_without_the_lowest_id(simpleapi):
    daemon = make_daemon(simpleapi)
    daemon._register_component_id('counter', 0)
    daemon._register_component_id('counter', 3)
    daemon.raw_value_cache["openWB/counter/3/get/power"] = 100

    daemon._update_grid_counter([{'id': 3, 'type': 'counter', 'children': []}])
    daemon._register_component_id('counter', 0)

    assert daemon.lowest_ids['counter'] == 3
    assert daemon.published == ["openWB/counter/3/get/power"]


def test_hierarchy_without_a_grid_counter_changes_nothing(simpleapi):
    daemon = make_daemon(simpleapi)
    daemon._register_component_id('counter', 0)

    daemon._update_grid_counter([{'id': 4, 'type': 'inverter', 'children': []}])

    assert daemon.lowest_ids['counter'] == 0


def make_io_daemon(simpleapi):
    daemon = make_daemon(simpleapi)
    daemon.lowest_ids['io'] = 1
    daemon.calls = []
    daemon._set_io_output = lambda *args: daemon.calls.append(args) or (True, "ok")
    return daemon


@pytest.mark.parametrize("topic_parts, expected", [
    (['io', '2', 'digital_output', 'DO1'], ('2', '1', 'DO1', 'digital_output')),
    (['io', '2', 'DO1'], ('2', '1', 'DO1', None)),
    (['io', 'analog', 'AO1'], ('1', '1', 'AO1', 'analog')),
    (['io', 'DO1'], ('1', '1', 'DO1', None)),
])
def test_io_set_topic(simpleapi, topic_parts, expected):
    daemon = make_io_daemon(simpleapi)

    assert daemon._handle_io_operation(topic_parts, '1') is True
    assert daemon.calls == [(expected[0], '1', expected[2], expected[3])]


def test_io_set_topic_needs_an_output_name(simpleapi):
    daemon = make_io_daemon(simpleapi)

    assert daemon._handle_io_operation(['io', '2'], '1') is False
    assert daemon.calls == []


def test_vehicle_and_manual_soc_have_mqtt_set_topics(simpleapi):
    daemon = make_daemon(simpleapi)
    calls = []
    daemon._set_vehicle = lambda cp, value: calls.append(('vehicle', cp, value)) or (True, "ok")
    daemon._set_manual_soc = lambda cp, value: calls.append(('manual_soc', cp, value)) or (True, "ok")

    assert daemon._handle_chargepoint_operation(['chargepoint', '3', 'vehicle'], '2') is True
    assert daemon._handle_chargepoint_operation(['chargepoint', '3', 'manual_soc'], '55') is True
    assert calls == [('vehicle', '3', '2'), ('manual_soc', '3', '55')]


def test_instant_charging_current_is_published_from_the_charge_template(simpleapi):
    daemon = make_daemon(simpleapi)
    daemon.lowest_ids = {'chargepoint': 3}
    daemon._publish_if_changed = lambda topic, value: daemon.published.append((topic, value))

    daemon._publish_charge_template_read_topics(
        '3', {'chargemode': {'instant_charging': {'current': 16}, 'pv_charging': {'min_current': 6}}})

    assert ("openWB/simpleAPI/chargepoint/3/instant_charging_current", 16) in daemon.published
    assert ("openWB/simpleAPI/chargepoint/instant_charging_current", 16) in daemon.published


def test_chargepoint_all_returns_the_charge_template_values_clients_set():
    daemon = FakeDaemon()
    daemon.charge_template_cache['3'] = {
        'chargemode': {'instant_charging': {'current': 16}, 'pv_charging': {'min_current': 6, 'min_soc': 20}}}

    result, _ = dispatch_read(ParameterHandler(daemon), {'get_chargepoint_all': '3'}, {}, False)

    assert result['chargepoint_3']['instant_charging_current'] == 16.0
    assert result['chargepoint_3']['minimal_pv_soc'] == 20


# ---- totals ----

class _TotalsDaemon:
    """Just the parts of the daemon that keep and publish the totals."""

    def __init__(self, simpleapi):
        cls = simpleapi.SimpleMQTTDaemon
        self.total_metrics = cls.TOTAL_METRICS
        self.total_value_cache = {c: {m: {} for m in ms} for c, ms in cls.TOTAL_METRICS.items()}
        self.total_sums = {c: {m: 0.0 for m in ms} for c, ms in cls.TOTAL_METRICS.items()}
        self.published = {}
        self._build_total_topic = lambda component, metric: cls._build_total_topic(self, component, metric)
        self._publish_if_changed = lambda topic, value: self.published.__setitem__(topic, value)
        self.update = lambda topic, value: cls._update_total_topics(self, topic, value)


@pytest.fixture
def totals(simpleapi):
    return _TotalsDaemon(simpleapi)


@pytest.mark.parametrize("topic, expected", [
    ("openWB/bat/2/get/power", "openWB/simpleAPI/bat/total/get/power"),
    ("openWB/bat/2/get/daily_exported", "openWB/simpleAPI/bat/total/get/daily_exported"),
    ("openWB/consumer/6/get/imported", "openWB/simpleAPI/consumer/total/get/imported"),
    ("openWB/consumer/6/get/daily_imported", "openWB/simpleAPI/consumer/total/get/daily_imported"),
    ("openWB/pv/1/get/exported", "openWB/simpleAPI/pv/total/get/exported"),
    ("openWB/chargepoint/3/get/power", "openWB/simpleAPI/chargepoint/total/power")])
def test_totals_are_published_for_pv_chargepoints_batteries_and_consumers(totals, topic, expected):
    totals.update(topic, 10.0)

    assert totals.published == {expected: 10.0}


def test_total_adds_up_the_components_and_follows_changes(totals):
    totals.update("openWB/bat/2/get/power", 100.0)
    totals.update("openWB/bat/3/get/power", -40.0)
    totals.update("openWB/bat/2/get/power", 120.0)

    assert totals.published["openWB/simpleAPI/bat/total/get/power"] == 80.0
    assert totals.total_sums['bat']['power'] == 80.0


@pytest.mark.parametrize("topic", [
    "openWB/bat/2/get/soc", "openWB/consumer/6/get/daily_exported", "openWB/pv/1/get/daily_exported",
    "openWB/chargepoint/3/get/daily_imported", "openWB/counter/0/get/power"])
def test_no_total_for_values_that_cannot_be_added_up(totals, topic):
    totals.update(topic, 5.0)

    assert totals.published == {}


@pytest.mark.parametrize("param, component, field, key", [
    ('get_battery_power', 'bat', 'power', 'battery_total'),
    ('get_battery_daily_exported', 'bat', 'daily_exported', 'battery_total'),
    ('get_consumer_power', 'consumer', 'power', 'consumer_total'),
    ('get_consumer_daily_imported', 'consumer', 'daily_imported', 'consumer_total')])
def test_http_total_for_batteries_and_consumers(param, component, field, key):
    daemon = SimpleNamespace(raw_value_cache={}, total_sums={component: {field: 321.5}}, lowest_ids={},
                             all_ids={}, primary_ids={})

    result, _ = dispatch_read(ParameterHandler(daemon), {param: 'total'}, {}, False)

    assert result == {key: {field: 321.5}}
