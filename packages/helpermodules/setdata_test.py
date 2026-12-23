from unittest.mock import Mock

import pytest

from helpermodules.setdata import SetData


@pytest.mark.parametrize("payload, expected", [
    (b"true", True),
    (b"false", False),
    (b"null", None),
    (b'"true"', None),
    (b"{}", None),
    (b"2", None),
])
def test_process_system_topic_update_feedback(payload, expected, mock_pub):
    setdata = SetData.__new__(SetData)
    topic = "openWB/set/system/update_feedback"
    msg = Mock(topic=topic, payload=payload)

    setdata.process_system_topic(msg)

    if expected is None:
        mock_pub.pub.assert_called_once_with(topic, "")
    else:
        assert mock_pub.pub.call_count == 2
        mock_pub.pub.assert_any_call("openWB/system/update_feedback", expected, retain=True)
        mock_pub.pub.assert_any_call(topic, "")


@pytest.mark.parametrize("payload, valid", [
    pytest.param(b"6000", True, id="number"),
    pytest.param(b"0", True, id="zero disables the check"),
    pytest.param(b'"6000"', False, id="string"),
    pytest.param(b"-1", False, id="negative"),
])
def test_process_bat_topic_config_max_power_is_validated(payload, valid, mock_pub):
    setdata = SetData.__new__(SetData)
    msg = Mock(topic="openWB/set/bat/4/config/max_power", payload=payload)

    setdata.process_bat_topic(msg)

    published = [call.args[0] for call in mock_pub.pub.call_args_list if call.args[1] != ""]
    assert (published == ["openWB/bat/4/config/max_power"]) is valid


def test_chargepoint_template_update_publishes_ev(monkeypatch, mock_pub):
    from threading import Event
    from types import SimpleNamespace

    from control.chargepoint.chargepoint_data import Config
    from helpermodules.subdata import SubData

    config = Config(_ev=7, template=1)
    chargepoint = SimpleNamespace(data=SimpleNamespace(config=config))
    monkeypatch.setattr(SubData, "cp_data", {"cp2": SimpleNamespace(chargepoint=chargepoint)})
    setdata = SetData.__new__(SetData)
    setdata.event_cp_config = Event()
    setdata.event_ev_template = Event()
    setdata.event_soc = Event()
    topic = "openWB/set/chargepoint/2/config/template"

    setdata.process_chargepoint_topic(Mock(topic=topic, payload=b"3"))

    published = mock_pub.pub.call_args_list[0]
    assert published.args[0] == "openWB/chargepoint/2/config"
    assert published.args[1]["ev"] == 7
    assert "_ev" not in published.args[1]
    assert published.args[1]["template"] == 3
    mock_pub.pub.assert_any_call(topic, "")


def test_process_optional_topic_rfid_tag_is_published(mock_pub):
    setdata = SetData.__new__(SetData)
    payload = b'{"key": "A1", "name": "Anna", "comment": ""}'
    msg = Mock(topic="openWB/set/optional/rfid/tags/A1", payload=payload)

    setdata.process_optional_topic(msg)

    assert mock_pub.pub.call_count == 2
    mock_pub.pub.assert_any_call("openWB/optional/rfid/tags/A1", {"key": "A1", "name": "Anna", "comment": ""},
                                 retain=True)
    mock_pub.pub.assert_any_call("openWB/set/optional/rfid/tags/A1", "")


def test_process_optional_topic_rfid_tag_null_removes_tag(mock_pub):
    setdata = SetData.__new__(SetData)
    msg = Mock(topic="openWB/set/optional/rfid/tags/A1", payload=b"null")

    setdata.process_optional_topic(msg)

    assert mock_pub.pub.call_count == 2
    mock_pub.pub.assert_any_call("openWB/optional/rfid/tags/A1", "")
    mock_pub.pub.assert_any_call("openWB/set/optional/rfid/tags/A1", "")
