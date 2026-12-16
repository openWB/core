from unittest.mock import MagicMock, Mock

import pytest

from modules.common.component_state import IoState
from modules.common.modbus import ModbusDataType
from modules.io_devices.king_pigeon_mxxt import api
from modules.io_devices.king_pigeon_mxxt.config import Mxxt, MxxtConfiguration


def create_config(host: str = "192.168.0.10", full_signal_range=None) -> Mxxt:
    return Mxxt(id=4, configuration=MxxtConfiguration(host=host, modbus_id=3, full_signal_range=full_signal_range))


@pytest.fixture
def client(monkeypatch) -> MagicMock:
    mock = MagicMock()
    mock.__enter__.return_value = mock
    monkeypatch.setattr(api, "ModbusTcpClient_", Mock(return_value=mock))
    return mock


def test_default_config():
    config = Mxxt()

    assert config.name == "King Pigeon MxxT"
    assert config.type == "king_pigeon_mxxt"
    assert config.configuration.model == "M120T"
    assert config.configuration.port == 502
    assert config.configuration.full_signal_range == {"AO1": False, "AO2": False}
    assert config.output == {"analog": {"AO1": 0, "AO2": 0},
                             "digital": {"DO1": False, "DO2": False, "DO3": False, "DO4": False}}
    assert config.input == {"analog": {}, "digital": {}}


def test_device_descriptor_creates_mxxt():
    assert isinstance(api.device_descriptor.configuration_factory(), Mxxt)


def test_write_analog_output_of_m120t(client):
    io = api.create_io(create_config(full_signal_range={"AO1": True, "AO2": False}))

    io.write({"AO1": 100, "AO2": 0}, None)

    assert [c.args[:3] for c in client.write_register.call_args_list] == [
        (0, 4095, ModbusDataType.INT_16), (1, 410, ModbusDataType.INT_16)]
    assert client.write_register.call_args.kwargs == {"unit": 3}


@pytest.mark.parametrize("output, address", [("DO1", 0), ("DO2", 1), ("DO3", 2), ("DO4", 3)])
def test_write_digital_output_of_m120t(client, output, address):
    io = api.create_io(create_config())
    io.io_state = IoState(digital_output={pin: False for pin in ("DO1", "DO2", "DO3", "DO4")})

    io.write(None, {output: True})

    client.write_single_coil.assert_called_once_with(address, True, unit=3)


def test_read_outputs_of_m120t(client):
    client.read_holding_registers.side_effect = [4095, 410]
    client.read_coils.return_value = [True, False, False, True]
    io = api.create_io(create_config(full_signal_range={"AO1": True, "AO2": False}))

    io.read()

    client.read_coils.assert_called_once_with(0, 4, unit=3)
    assert io.io_state.analog_output == {"AO1": 100, "AO2": 0}
    assert io.io_state.digital_output == {"DO1": True, "DO2": False, "DO3": False, "DO4": True}


def test_client_is_created_with_configured_host_and_port(client):
    api.create_io(Mxxt(configuration=MxxtConfiguration(host="192.168.0.20", port=1502)))

    api.ModbusTcpClient_.assert_called_once_with("192.168.0.20", 1502)
