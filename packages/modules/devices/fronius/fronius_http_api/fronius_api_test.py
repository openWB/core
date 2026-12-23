import hashlib
import re
from unittest.mock import Mock

import pytest

from modules.devices.fronius.fronius_http_api import fronius_api
from modules.devices.fronius.fronius_http_api.fronius_api import FroniusWR

REALM = "Webinterface area"
PASSWORD = "geheimes-passwort"


def _h(text, algorithm):
    data = text.encode("utf-8")
    return hashlib.sha256(data).hexdigest() if algorithm == "SHA256" else hashlib.md5(data).hexdigest()


class FakeInverter:
    """Digest-Gegenstelle: akzeptiert nur die angegebene Variante."""

    def __init__(self, user, ha1_alg, alg):
        self.user = user
        self.ha1_alg = ha1_alg
        self.alg = alg
        self.nonce = 1
        self.calls = 0

    def _challenge(self, status):
        response = Mock()
        response.status_code = status
        self.nonce += 1
        response.headers = {"X-WWW-Authenticate":
                            f'Digest realm="{REALM}", nonce="n{self.nonce}", qop="auth", algorithm="SHA256"'}
        return response

    def request(self, method, url, params, headers, data, timeout):
        self.calls += 1
        header = headers.get("Authorization", "")
        fields = dict(re.findall(r'(\w+)="?([^",]*)"?', header))
        if fields.get("nonce") == f"n{self.nonce}" and fields.get("username") == self.user:
            ha1 = _h(f"{self.user}:{REALM}:{PASSWORD}", self.ha1_alg)
            ha2 = _h(f"{method}:{fields['uri']}", self.alg)
            expected = _h(f"{ha1}:{fields['nonce']}:{fields['nc']}:{fields['cnonce']}:auth:{ha2}", self.alg)
            if fields.get("response") == expected and fields.get("algorithm") == self.alg:
                response = self._challenge(200)
                response.headers = {"Authentication-Info": f'nonce="n{self.nonce}"'}
                return response
        return self._challenge(401)


def _api(user, auth_algorithm="SHA256"):
    api = FroniusWR.__new__(FroniusWR)
    api.usable_password_hash_methods = ["SHA256", fronius_api.SHA256_HA1_MD5, "MD5", "MD5"]
    api._last_password_hash_method_index = -1
    api.password_hash = None
    api.subsequent_login = False
    api.ncvalue_num = 1
    api.cnonce = "abc"
    api.login_attempts = 0
    api.address = "192.0.2.1"
    api.nonce = 0
    api.user = user
    api.password = PASSWORD
    api.api_config = Mock(commands_login_path="/api/commands/Login", auth_algorithm=auth_algorithm)
    return api


@pytest.mark.parametrize("ha1_alg, alg, method", [
    ("MD5", "SHA256", fronius_api.SHA256_HA1_MD5),   # GEN24 ab 1.42
    ("SHA256", "SHA256", "SHA256"),
    ("MD5", "MD5", "MD5"),
])
def test_send_request_finds_working_digest(monkeypatch, ha1_alg, alg, method):
    inverter = FakeInverter("technician", ha1_alg, alg)
    monkeypatch.setattr(fronius_api.requests, "request", inverter.request)
    monkeypatch.setattr(fronius_api.time, "sleep", lambda s: None)
    api = _api("Technician")

    response = api.send_request("/api/config/powerunit", auth=True)

    assert response.status_code == 200
    assert api.password_hash == method
    assert api.subsequent_login is True


def test_login_fails_with_wrong_password(monkeypatch):
    inverter = FakeInverter("technician", "MD5", "SHA256")
    monkeypatch.setattr(fronius_api.requests, "request", inverter.request)
    monkeypatch.setattr(fronius_api.time, "sleep", lambda s: None)
    api = _api("Technician")
    api.password = "falsches-passwort"

    with pytest.raises(fronius_api.FroniusLoginError):
        api.send_request("/api/config/powerunit", auth=True)
