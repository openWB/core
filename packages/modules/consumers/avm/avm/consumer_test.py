import time

import pytest

from helpermodules.pub import Pub
from modules.consumers.avm.avm import consumer
from modules.consumers.avm.avm.config import Avm, AvmConfiguration

ADDRESS = "192.0.2.1"
DEVICE_LIST = """<devicelist>
    <device identifier="08761 0000434">
        <present>1</present>
        <name>Heizstab</name>
        <switch><state>1</state></switch>
        <powermeter><voltage>230000</voltage><power>1500000</power><energy>4200</energy></powermeter>
        <temperature><celsius>215</celsius></temperature>
    </device>
</devicelist>"""


def create_consumer(requests_mock, session_id, session_mtime):
    requests_mock.post(f"http://{ADDRESS}/login_sid.lua", text="<SessionInfo><SID>new</SID></SessionInfo>")
    requests_mock.get(f"http://{ADDRESS}/webservices/homeautoswitch.lua", text=DEVICE_LIST)
    return consumer.create_consumer(Avm(id=7, configuration=AvmConfiguration(
        ip_address=ADDRESS, name="Heizstab", session_id=session_id, session_mtime=session_mtime)))


def count_logins(requests_mock):
    return sum(request.method == "POST" for request in requests_mock.request_history)


@pytest.mark.parametrize("session_id, age", [(None, 0), ("old", 301)])
def test_renewed_session_is_kept_in_memory(requests_mock, mock_pub, session_id, age):
    device = create_consumer(requests_mock, session_id, time.time() - age)

    state = device.module_updater()
    device.module_updater()

    assert state.power == 1500
    assert device.config.configuration.session_id == "new"
    assert "sid=new" in requests_mock.last_request.url
    assert count_logins(requests_mock) == 1
    # Veröffentlichen der Konfiguration würde ein Gerät anlegen oder den Verbraucher neu erstellen.
    Pub().pub.assert_not_called()


def test_valid_session_is_reused(requests_mock, mock_pub):
    device = create_consumer(requests_mock, "valid", time.time())

    device.module_updater()

    assert "sid=valid" in requests_mock.last_request.url
    assert count_logins(requests_mock) == 0
    Pub().pub.assert_not_called()
