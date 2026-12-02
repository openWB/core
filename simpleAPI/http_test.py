import importlib
import logging
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from src.authenticator import Authenticator
from src.broker_access import BrokerAccess
from src.http_server import SimpleAPIServer
from src.parameter_handler import ParameterHandler

LIVE_VALUES = '{"time": "12:00", "pv": [1, 2.5], "name": "a/b \\"q\\""}'


@pytest.fixture(scope="module")
def simpleapi():
    with patch("logging.handlers.RotatingFileHandler", lambda *args, **kwargs: logging.NullHandler()):
        return importlib.import_module("simpleapi")


@pytest.fixture
def daemon(simpleapi):
    daemon = simpleapi.SimpleMQTTDaemon.__new__(simpleapi.SimpleMQTTDaemon)
    daemon.lowest_ids, daemon.all_ids, daemon.total_sums = {}, {}, {}
    daemon.primary_ids, daemon.value_cache = {}, {}
    daemon.raw_value_cache, daemon.charge_template_cache = {}, {}
    daemon.user_management_active = False
    daemon._request_publisher = threading.local()
    return daemon


@pytest.fixture
def server(daemon):
    config = {'api': {}}
    authenticator = Authenticator(lambda user, password: True)
    http_server = SimpleAPIServer(('127.0.0.1', 0), daemon, ParameterHandler(daemon), authenticator,
                                  BrokerAccess(), config)
    thread = threading.Thread(target=http_server.serve_forever, daemon=True)
    thread.start()
    yield http_server
    http_server.shutdown()
    http_server.server_close()


def get(server, query, headers=None):
    url = f"http://127.0.0.1:{server.server_address[1]}/?{query}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {})) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()


def test_live_values_topic_is_kept_as_the_unparsed_string(daemon):
    daemon.client = SimpleNamespace()
    message = SimpleNamespace(topic="openWB/graph/lastlivevaluesJson", payload=LIVE_VALUES.encode())

    daemon._on_message(daemon.client, None, message)

    assert daemon.raw_value_cache["openWB/graph/lastlivevaluesJson"] == LIVE_VALUES


@pytest.mark.parametrize("query", ["get_lastlivevaluesjson=1", "get_lastlivevaluesjson=1&raw=true"])
def test_get_lastlivevaluesjson_returns_the_stored_json_unchanged(server, daemon, query):
    daemon.raw_value_cache["openWB/graph/lastlivevaluesJson"] = LIVE_VALUES

    assert get(server, query) == (200, LIVE_VALUES)


def test_get_lastlivevaluesjson_is_a_recognized_parameter_without_data(server):
    status, _ = get(server, "get_lastlivevaluesjson=1")

    assert status == 200


# ---- the configuration ----

def test_default_configuration_holds_no_credentials_and_no_auth_section():
    import json
    from pathlib import Path
    config = json.loads((Path(simpleapi_path()) / "data/config/simpleapi_config.json").read_text())

    assert config['username'] is None and config['password'] is None
    assert 'auth' not in config and config['broker']['port'] == 8883


def simpleapi_path():
    from pathlib import Path
    return Path(__file__).resolve().parents[1]


def test_bearer_header_does_not_authenticate_and_is_ignored(server, daemon):
    daemon.raw_value_cache["openWB/graph/lastlivevaluesJson"] = "{}"

    assert get(server, "get_lastlivevaluesjson=1", {'Authorization': 'Bearer anything'}) == (200, "{}")
