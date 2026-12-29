import pytest

from helpermodules.logger import redact_sensitive_info


@pytest.mark.parametrize("message, expected", [
    pytest.param("connection to ws://openwb:secret@ocpp.example.com/v16/ established",
                 "connection to ws://openwb:***REDACTED***@ocpp.example.com/v16/ established",
                 id="websocket url"),
    pytest.param("wss://openwb:secret@ocpp.example.com:443/v16/",
                 "wss://openwb:***REDACTED***@ocpp.example.com:443/v16/",
                 id="port is kept"),
    pytest.param('{"url": "ws://openwb:secret@ocpp.example.com/v16/", "version": "1.6"}',
                 '{"url": "ws://openwb:***REDACTED***@ocpp.example.com/v16/", "version": "1.6"}',
                 id="url embedded in json"),
    pytest.param("ws://user:p@ssword@host/",
                 "ws://user:***REDACTED***@host/",
                 id="at sign within password"),
    pytest.param("ws://openwb:***REDACTED***@ocpp.example.com/v16/",
                 "ws://openwb:***REDACTED***@ocpp.example.com/v16/",
                 id="already redacted"),
])
def test_redact_url_credentials(message, expected):
    assert redact_sensitive_info(message) == expected


@pytest.mark.parametrize("message", [
    pytest.param("http://192.168.1.5:8080/api?value=1", id="url without credentials"),
    pytest.param("https://api.example.com/mail?to=someone@example.com", id="at sign in query"),
    pytest.param("http://host:8080 unreachable, contact someone@example.com", id="mail address after url"),
])
def test_keep_url_without_credentials(message):
    assert redact_sensitive_info(message) == message


def test_redact_url_credentials_and_known_field():
    message = '{"url": "ws://openwb:secret@ocpp.example.com/v16/", "password": "abc123"}'
    expected = '{"url": "ws://openwb:***REDACTED***@ocpp.example.com/v16/", "password": "***REDACTED***"}'

    assert redact_sensitive_info(message) == expected


def test_redact_url_credentials_with_sensitive_field_as_user_name():
    # If the user name matches an entry of KNOWN_SENSITIVE_FIELDS, the field pattern applies on
    # top and truncates the url. The password is removed in that case as well.
    assert redact_sensitive_info("ws://token:secret@ocpp.example.com/v16/") == "ws://token=***REDACTED***"


def test_redact_client_secret():
    message = '{"client_id": "abc", "client_secret": "xyz"}'
    expected = '{"client_id": "abc", "client_secret": "***REDACTED***"}'

    assert redact_sensitive_info(message) == expected


@pytest.mark.parametrize("message, expected", [
    pytest.param("{'portal_username': 'user', 'portal_password': 'abc123', 'rscp_key': 'xyz'}",
                 "{'portal_username': 'user', 'portal_password': '***REDACTED***', 'rscp_key': '***REDACTED***'}",
                 id="e3dc configuration as dict"),
    pytest.param('{"smb_password": "abc123", "sponsor_token": "xyz"}',
                 '{"smb_password": "***REDACTED***", "sponsor_token": "***REDACTED***"}',
                 id="prefixed keys in json"),
    pytest.param("{'portal_password': \"it's secret\"}",
                 "{'portal_password': '***REDACTED***'}",
                 id="repr of a value with an apostrophe"),
    pytest.param("{'api_key': 'abc', 'secret_key': 'def'}",
                 "{'api_key': '***REDACTED***', 'secret_key': '***REDACTED***'}",
                 id="key fields"),
])
def test_redact_prefixed_and_key_fields(message, expected):
    assert redact_sensitive_info(message) == expected


def test_keep_keys_that_only_contain_a_sensitive_word():
    message = "{'max_tokens': 5, 'passwords_changed': 'no', 'turkey': 'x'}"
    assert redact_sensitive_info(message) == message


@pytest.mark.parametrize("message, expected", [
    pytest.param("{'portal_password': 'it\\'s \"x\" secret', 'name': 'a'}",
                 "{'portal_password': '***REDACTED***', 'name': 'a'}",
                 id="escaped single quote in value"),
    pytest.param('{"smb_password": "ab\\"cd", "name": "a"}',
                 '{"smb_password": "***REDACTED***", "name": "a"}',
                 id="escaped double quote in value"),
    pytest.param('{"accessKey": "abc", "secretKey": "def"}',
                 '{"accessKey": "***REDACTED***", "secretKey": "***REDACTED***"}',
                 id="camel case keys"),
    pytest.param('{"smb_password" : "abc"}',
                 '{"smb_password": "***REDACTED***"}',
                 id="whitespace before colon"),
])
def test_redact_edge_cases(message, expected):
    assert redact_sensitive_info(message) == expected


@pytest.mark.parametrize("message, expected", [
    pytest.param("GET /services/vehicles/WVWZZZE15TP012345/download HTTP/1.1",
                 "GET /services/vehicles/WVWZZZE15XXXXXXXX/download HTTP/1.1",
                 id="vin in url path"),
    pytest.param('"name": "20261229145334_WVWZZZE15TP012345.zip"',
                 '"name": "20261229145334_WVWZZZE15XXXXXXXX.zip"',
                 id="vin in file name"),
    pytest.param("vin=WAUZZZF21LN012345, other vin=TMBJJ7NE5K0123456",
                 "vin=WAUZZZF21XXXXXXXX, other vin=TMBJJ7NE5XXXXXXXX",
                 id="several vins"),
    pytest.param("WVWZZZE15XXXXXXXX", "WVWZZZE15XXXXXXXX", id="already masked"),
])
def test_redact_vin(message, expected):
    assert redact_sensitive_info(message) == expected


@pytest.mark.parametrize("message", [
    pytest.param("ABCDEFGHJKLMNPRST", id="letters only"),
    pytest.param("12345678901234567", id="digits only"),
    pytest.param("WVWZZZE15TP01234", id="one character too short"),
    pytest.param("WVWZZZE15TP0123456", id="one character too long"),
    pytest.param("IOQIOQ12345678901", id="letters that a vin never contains"),
    pytest.param("wvwzzze15tp012345", id="lower case"),
])
def test_keep_what_is_no_vin(message):
    assert redact_sensitive_info(message) == message


@pytest.mark.parametrize("message, expected", [
    pytest.param("https://portal.example.com/login?code=abcDEF123456789&state=x",
                 "https://portal.example.com/login?code=***REDACTED***&state=x",
                 id="code in query"),
    pytest.param("redirect.html?foo=1&amp;code=abcDEF123456789&amp;state=x",
                 "redirect.html?foo=1&amp;code=***REDACTED***&amp;state=x",
                 id="code in html escaped query"),
    pytest.param("code=abcDEF123456789", "code=***REDACTED***", id="code at the start"),
])
def test_redact_auth_code(message, expected):
    assert redact_sensitive_info(message) == expected


@pytest.mark.parametrize("message", [
    pytest.param("HTTP code=200", id="short status code"),
    pytest.param("status_code=1234567890", id="field that only ends in code"),
    pytest.param("zipcode=12345678", id="zipcode"),
    pytest.param("country_code: DE", id="no equals sign"),
])
def test_keep_codes_that_are_no_auth_codes(message):
    assert redact_sensitive_info(message) == message


# built from parts, a literal token in the source is reported by secret scanners
FAKE_TOKEN = "eyJ" + "hbGciOiJSUzI1NiJ9abcdef"
FAKE_JWT = ".".join([FAKE_TOKEN, "eyJ" + "zdWIiOiIxMjM0NTY3ODkwIn0", "c2lnbmF0dXJlMTIzNDU2"])


@pytest.mark.parametrize("message, expected", [
    pytest.param(f"id_token: {FAKE_JWT} done",
                 "id_token: ***REDACTED*** done",
                 id="jwt with three parts"),
    pytest.param(f"state={FAKE_TOKEN}&x=1",
                 "state=***REDACTED***&x=1",
                 id="token without dots"),
    pytest.param(f"<a href=\"/x?code={FAKE_TOKEN}\">",
                 "<a href=\"/x?code=***REDACTED***\">",
                 id="token as code in html"),
])
def test_redact_jwt(message, expected):
    assert redact_sensitive_info(message) == expected


def test_keep_short_text_starting_like_a_jwt():
    assert redact_sensitive_info("eyJ is no token") == "eyJ is no token"


@pytest.mark.parametrize("message, expected", [
    pytest.param('{"@type":"EmailPasswordForm","email":"user@example.com","password":null}',
                 '{"@type":"EmailPasswordForm","email": "***REDACTED***","password":null}',
                 id="email in json"),
    pytest.param("GET /login?email=user@example.com&lang=de",
                 "GET /login?email=***REDACTED***&lang=de",
                 id="email in query"),
    pytest.param("{'user_email': 'user@example.com', 'name': 'a'}",
                 "{'user_email': '***REDACTED***', 'name': 'a'}",
                 id="prefixed key in dict"),
])
def test_redact_email(message, expected):
    assert redact_sensitive_info(message) == expected


def test_keep_mail_address_that_is_not_a_field():
    message = "contact someone@example.com for help, email notification sent"
    assert redact_sensitive_info(message) == message
