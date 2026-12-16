import hashlib
import hmac
from unittest.mock import Mock

import pytest

from modules.devices.ecoflow.stream import device
from modules.devices.ecoflow.stream.device import (check_response, generate_sign, get_main_serial,
                                                   get_signed_headers)


def test_check_response_ok():
    check_response({"code": "0", "data": {"powGetPvSum": 1.0}}, "SN1", None)


def test_check_response_without_data_hints_main_serial():
    response = {"code": "0", "message": "Success"}

    with pytest.raises(Exception, match="Hauptgeräts ist SN2"):
        check_response(response, "SN1", "SN2")
    with pytest.raises(Exception, match="Hauptgeräts ist SN9"):
        check_response(response, "SN1", "SN9")


def test_check_response_without_data_and_unknown_main_serial():
    with pytest.raises(Exception, match="keine Daten.*Hauptgeräts"):
        check_response({"code": "0"}, "SN1", None)


def test_check_response_api_error():
    with pytest.raises(Exception, match="code 7000"):
        check_response({"code": "7000", "message": "signature failed"}, "SN1", None)


def test_generate_sign_includes_sorted_params():
    sorted_sign = generate_sign("ak", "sk", "1", "n", {"a": "1", "sn": "SN1"})

    assert sorted_sign == generate_sign("ak", "sk", "1", "n", {"sn": "SN1", "a": "1"})
    assert sorted_sign != generate_sign("ak", "sk", "1", "n")


def test_signed_headers_sign_serial_without_content_type():
    headers = get_signed_headers("ak", "sk", "SN1")

    assert "Content-Type" not in headers
    signed = f"sn=SN1&accessKey=ak&nonce={headers['nonce']}&timestamp={headers['timestamp']}"
    assert headers["sign"] == hmac.new(b"sk", signed.encode(), hashlib.sha256).hexdigest()


def test_get_main_serial(monkeypatch):
    session = Mock()
    session.get.return_value.json.return_value = {"code": "0", "data": {"sn": "SN2"}}
    monkeypatch.setattr(device.req, "get_http_session", lambda: session)

    assert get_main_serial("ak", "sk", "SN1") == "SN2"
    assert session.get.call_args.args[0] == "https://api-e.ecoflow.com/iot-open/sign/device/system/main/sn?sn=SN1"
    assert "Content-Type" not in session.get.call_args.kwargs["headers"]


@pytest.mark.parametrize("response", [{"code": "0"}, {"code": "7000", "message": "signature failed"}])
def test_get_main_serial_invalid_response_raises(monkeypatch, response):
    session = Mock()
    session.get.return_value.json.return_value = response
    monkeypatch.setattr(device.req, "get_http_session", lambda: session)

    with pytest.raises(Exception, match="Hauptgerät nicht ermittelbar"):
        get_main_serial("ak", "sk", "SN1")
