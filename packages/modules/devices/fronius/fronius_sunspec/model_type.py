#!/usr/bin/env python3
from modules.common import modbus
from modules.common.modbus import ModbusDataType

# Die Fronius-Tabellen zählen Register ab 1 (40001 = "SunS"), Modbus adressiert ab 0: Adresse = Register - 1.
# Bei "SunSpec Model Type: int + SF" ist das Wechselrichtermodell 10 Register kürzer als bei "float",
# die folgenden Modelle 160 (MPPT) und 124 (Speicher) liegen daher 10 Register tiefer.
INT_SF_OFFSET = -10


def is_float(client: modbus.ModbusTcpClient_, unit: int) -> bool:
    # Kennung des ersten Modells nach Common: 111-113 bzw. 211-213 bei float, 101-103 bzw. 201-203 bei int + SF
    model_id = client.read_holding_registers(40069, ModbusDataType.UINT_16, unit=unit)
    return model_id in (111, 112, 113, 211, 212, 213)
