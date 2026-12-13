import logging

import pytest

from modules.vehicles.polestar import auth
from modules.vehicles.polestar.auth import BASE_URL, PolestarAuth

AUTHORIZE = "https://polestarid.eu.polestar.com/as/authorization.oauth2"
KEYCLOAK_ACTION = "https://auth.polestar.com/realms/polestar/login-actions/authenticate?session_code=abc"
CALLBACK = "https://www.polestar.com/sign-in-callback"


def keycloak_page(page_id="login", action=None):
    action = action or KEYCLOAK_ACTION.replace("/", "\\/").replace("&", "&amp;")
    return f'<script>const kcContext = {{"loginAction": "{action}", "pageId": "{page_id}"}};</script>'


@pytest.fixture
def polestar(requests_mock):
    requests_mock.get(f"{BASE_URL}/.well-known/openid-configuration",
                      json={"token_endpoint": f"{BASE_URL}/as/token.oauth2", "authorization_endpoint": AUTHORIZE})
    return PolestarAuth("user", "secret", "VIN123")


def start_at_keycloak(requests_mock, page=None):
    requests_mock.get(AUTHORIZE, status_code=302, headers={"Location": KEYCLOAK_ACTION.split("/login-actions")[0]})
    requests_mock.get(KEYCLOAK_ACTION.split("/login-actions")[0], text=page or keycloak_page())


def test_keycloak_login_returns_code(requests_mock, polestar):
    start_at_keycloak(requests_mock)
    requests_mock.post(KEYCLOAK_ACTION, status_code=302,
                       headers={"Location": f"{BASE_URL}/as/resume/as/x/resume?cb=1"})
    requests_mock.get(f"{BASE_URL}/as/resume/as/x/resume?cb=1", status_code=302,
                      headers={"Location": f"{CALLBACK}?code=the-code&state=s"})

    assert polestar._get_auth_code() == "the-code"
    assert requests_mock.request_history[-2].method == "POST"
    assert requests_mock.request_history[-2].text == "username=user&password=secret&credentialId="


def test_callback_page_is_not_fetched(requests_mock, polestar):
    start_at_keycloak(requests_mock)
    requests_mock.post(KEYCLOAK_ACTION, status_code=302, headers={"Location": f"{CALLBACK}?code=the-code"})
    callback = requests_mock.get(CALLBACK, text="should not be requested")

    assert polestar._get_auth_code() == "the-code"
    assert callback.call_count == 0


def test_relative_login_action_is_resolved(requests_mock, polestar):
    start_at_keycloak(requests_mock, keycloak_page(action="\\/realms\\/polestar\\/login-actions\\/authenticate"))
    target = requests_mock.post("https://auth.polestar.com/realms/polestar/login-actions/authenticate",
                                status_code=302, headers={"Location": f"{CALLBACK}?code=the-code"})

    assert polestar._get_auth_code() == "the-code"
    assert target.call_count == 1


def test_existing_session_skips_login_form(requests_mock, polestar):
    requests_mock.get(AUTHORIZE, status_code=302, headers={"Location": f"{CALLBACK}?code=the-code&state=s"})

    assert polestar._get_auth_code() == "the-code"


def test_plain_http_redirect_to_polestar_is_upgraded(requests_mock, polestar):
    requests_mock.get(AUTHORIZE, status_code=302, headers={"Location": "http://polestarid.eu.polestar.com/step"})
    requests_mock.get("https://polestarid.eu.polestar.com/step", text=keycloak_page())
    requests_mock.post(KEYCLOAK_ACTION, status_code=302, headers={"Location": f"{CALLBACK}?code=the-code"})

    assert polestar._get_auth_code() == "the-code"
    assert all(r.scheme == "https" for r in requests_mock.request_history)


def test_invalid_credentials_return_none(requests_mock, polestar, caplog):
    start_at_keycloak(requests_mock)
    requests_mock.post(KEYCLOAK_ACTION, text=keycloak_page() + "Invalid username or password")

    with caplog.at_level(logging.ERROR, logger=auth.__name__):
        assert polestar._get_auth_code() is None
    assert "check username/password" in caplog.text


def test_additional_login_step_is_reported(requests_mock, polestar, caplog):
    start_at_keycloak(requests_mock)
    requests_mock.post(KEYCLOAK_ACTION, text=keycloak_page(page_id="login-otp"))

    with caplog.at_level(logging.ERROR, logger=auth.__name__):
        assert polestar._get_auth_code() is None
    assert "login-otp" in caplog.text
    assert "not supported" in caplog.text


def test_redirect_loop_is_stopped(requests_mock, polestar, caplog):
    requests_mock.get(AUTHORIZE, status_code=302, headers={"Location": AUTHORIZE})

    with caplog.at_level(logging.ERROR, logger=auth.__name__):
        assert polestar._get_auth_code() is None
    assert "too many redirects" in caplog.text
    assert len([r for r in requests_mock.request_history if r.url.startswith(AUTHORIZE)]) \
        == 1 + auth.MAX_LOGIN_REDIRECTS


def test_credentials_are_not_sent_to_other_hosts(requests_mock, polestar, caplog):
    start_at_keycloak(requests_mock, keycloak_page(action="https://evil.example.com/login"))
    stolen = requests_mock.post("https://evil.example.com/login", text="")

    with caplog.at_level(logging.ERROR, logger=auth.__name__):
        assert polestar._get_auth_code() is None
    assert stolen.call_count == 0
    assert "not an https polestar.com URL" in caplog.text


@pytest.mark.parametrize("target", ["https://evil.example.com/next", "http://evil.example.com/next",
                                    "https://polestar.com.evil.example/next", "ftp://polestar.com/next"])
def test_redirects_to_other_hosts_are_not_followed(requests_mock, polestar, caplog, target):
    requests_mock.get(AUTHORIZE, status_code=302, headers={"Location": target})
    other = requests_mock.get(target, text="")

    with caplog.at_level(logging.ERROR, logger=auth.__name__):
        assert polestar._get_auth_code() is None
    assert other.call_count == 0
    assert "non-polestar.com or non-https" in caplog.text


def test_legacy_pingfederate_login_still_works(requests_mock, polestar):
    requests_mock.get(AUTHORIZE, text='<script>var x = {url: "/as/abc/resume/as/authorization.ping"};</script>')
    requests_mock.post(f"{BASE_URL}/as/abc/resume/as/authorization.ping", status_code=200,
                       text="ok")

    # the legacy flow reads the code from the final request URL, which the mock does not follow: only the
    # hand-over of the resume path and the credentials is checked here
    polestar._get_auth_code()
    assert requests_mock.request_history[-1].text == "pf.username=user&pf.pass=secret"
