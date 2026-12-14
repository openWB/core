from unittest.mock import patch

import pytest

from modules.common.configurable_consumer import SetLimitData
from modules.common.modbus import ModbusDataType
from modules.consumers.my_pv.elwa_e.config import Elwa
from modules.consumers.my_pv.elwa_e.consumer import Register, create_consumer


@pytest.mark.parametrize("fuse,power,limit,expected", [
    (13, 1000, 0, 0),
    (16, 1000, 500, 500),
    (13, 1000, 1500, 1600),
    (16, 1000, 1500, 1500),
    (13, 1000, 1000, 1000),
    (13, 1000, 3900, 4000),
    (13, 1000, -100, 0),
])
def test_power_limit(fuse, power, limit, expected):
    with patch("modules.consumers.my_pv.elwa_e.consumer.ModbusTcpClient_") as client_factory:
        client = client_factory.return_value
        client.read_holding_registers.return_value = fuse
        client.read_holding_registers_bulk.return_value = {
            Register.POWER: power, Register.TEMP0: 400, Register.STATE: 2,
        }
        consumer = create_consumer(Elwa())
        consumer.module_updater()
        consumer.module_set_power_limit(limit, SetLimitData())

    client.read_holding_registers.assert_called_once_with(1014, ModbusDataType.INT_16, unit=1)
    client.write_register.assert_called_once_with(1000, expected, data_type=ModbusDataType.INT_16, unit=1)


def test_boost_does_not_write_power_limit():
    with patch("modules.consumers.my_pv.elwa_e.consumer.ModbusTcpClient_") as client_factory:
        client = client_factory.return_value
        client.read_holding_registers.return_value = 13
        client.read_holding_registers_bulk.return_value = {
            Register.POWER: 1000, Register.TEMP0: 400, Register.STATE: 4,
        }
        consumer = create_consumer(Elwa())
        consumer.module_updater()
        consumer.module_set_power_limit(0, SetLimitData())

    client.write_register.assert_not_called()
