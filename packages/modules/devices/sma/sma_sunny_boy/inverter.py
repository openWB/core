#!/usr/bin/env python3
import logging
from typing import Any, TypedDict

from pymodbus.exceptions import ConnectionException, ModbusIOException

from modules.common import modbus
from modules.common.abstract_device import AbstractInverter
from modules.common.component_state import InverterState
from modules.common.component_type import ComponentDescriptor
from modules.common.fault_state import ComponentInfo, FaultState
from modules.common.modbus import ModbusDataType
from modules.common.store import get_component_value_store
from modules.devices.sma.sma_sunny_boy.config import SmaSunnyBoyInverterSetup
from modules.devices.sma.sma_sunny_boy.inv_version import SmaInverterVersion
from modules.common.simcount import SimCounter
from modules.common.utils.peak_filter import PeakFilter
from modules.common.component_type import ComponentType

log = logging.getLogger(__name__)


class KwargsDict(TypedDict):
    client: modbus.ModbusTcpClient_
    device_id: int


class SmaSunnyBoyInverter(AbstractInverter):
    # SMA-Sentinel-Werte für "kein gültiger Wert" -- abhängig vom Modbus-Registertyp.
    # SMA_INT16_NAN und SMA_INT32_NAN sind bewusst NEGATIV definiert: Der Modbus-Client
    # (modules.common.modbus) dekodiert Register vom Typ INT_16/INT_32 direkt beim Lesen
    # anhand ihres Datentyps als signed Integer (pymodbus decode_16bit_int/decode_32bit_int).
    # Der SMA-Sentinel 0x8000 bzw. 0x8000 0000 (per SMA-Doku für vorzeichenbehaftete
    # Formate definiert) hat das höchstwertige Bit gesetzt und wird deshalb schon beim
    # Auslesen automatisch zu -32768 bzw. -2147483648 -- nicht zum positiven Bitmuster-Wert.
    # SMA_UINT32_NAN/SMA_UINT64_NAN bleiben dagegen positiv, weil UINT_32/UINT_64 unsigned
    # dekodiert werden und dort kein Vorzeichenbit existiert.
    # Ausführliche Herleitung/Diskussion siehe PR #3675.
    SMA_INT16_NAN = -0x8000
    SMA_INT32_NAN = -0x80000000
    SMA_UINT32_NAN = 0xFFFFFFFF
    SMA_UINT64_NAN = 0xFFFFFFFFFFFFFFFF

    def __init__(self,
                 component_config: SmaSunnyBoyInverterSetup,
                 **kwargs: Any) -> None:
        self.component_config = component_config
        self.kwargs: KwargsDict = kwargs

    @staticmethod
    def check_nan(value: int, nan_value: int, default_value: int = 0) -> "tuple[int, bool]":
        """Prüft einen Rohwert direkt beim Auslesen gegen den zum jeweiligen
        Registertyp passenden NaN-Sentinel. Multiplikator/Vorzeichen werden
        erst NACH diesem Check auf den Rückgabewert angewendet -- so bleibt
        der Vergleich immer exakt beim Rohwert und es kann kein Vorzeichen-
        Fehler beim getrennten Nachbilden des Sentinels mehr passieren.
        Gibt (Wert bzw. default_value, ob NaN erkannt wurde) zurück.
        """
        if value == nan_value:
            return default_value, True
        return value, False

    def initialize(self) -> None:
        self.tcp_client = self.kwargs['client']
        self.store = get_component_value_store(self.component_config.type, self.component_config.id)
        self.fault_state = FaultState(ComponentInfo.from_component_config(self.component_config))
        self.sim_counter = SimCounter(self.kwargs['device_id'], self.component_config.id, self.component_config.type)
        self.peak_filter = PeakFilter(ComponentType.INVERTER, self.component_config.id, self.fault_state)

    def update(self) -> None:
        try:
            with self.tcp_client:
                self._read_values()
        except (ConnectionException, ModbusIOException) as error:
            # Nachts ist der Wechselrichter möglicherweise abgeschaltet; ein
            # Ausfall am Tag lässt sich nicht davon unterscheiden.
            self.store.set(InverterState(power=0, dc_power=0, exported=None))
            self.fault_state.warning(
                f"Wechselrichter nicht erreichbar oder in Nachtabschaltung; PV-Leistung wird mit 0 W angenommen.")

    def _read_values(self) -> None:
        unit = self.component_config.configuration.modbus_id

        if self.component_config.configuration.version == SmaInverterVersion.default:
            power_total, power_is_nan = self.check_nan(
                self.tcp_client.read_holding_registers(30775, ModbusDataType.INT_32, unit=unit),
                self.SMA_INT32_NAN)
            power_total *= -1

            # default_value=nan_value: bei NaN bleibt der reale Sentinel-Wert erhalten,
            # damit er in der ValueError-Meldung unten sichtbar ist (statt ihn mit 0 zu überschreiben).
            energy, energy_is_nan = self.check_nan(
                self.tcp_client.read_holding_registers(30529, ModbusDataType.UINT_32, unit=unit),
                self.SMA_UINT32_NAN, self.SMA_UINT32_NAN)

            dc1, _ = self.check_nan(
                self.tcp_client.read_holding_registers(30773, ModbusDataType.INT_32, unit=unit), self.SMA_INT32_NAN)
            dc2, _ = self.check_nan(
                self.tcp_client.read_holding_registers(30961, ModbusDataType.INT_32, unit=unit), self.SMA_INT32_NAN)
            dc_power = (dc1 + dc2) * -1

            currents = self.tcp_client.read_holding_registers(30977, [ModbusDataType.INT_32] * 3, unit=unit)
            if all(c == self.SMA_INT32_NAN for c in currents):
                currents = None
            else:
                currents = [self.check_nan(c, self.SMA_INT32_NAN)[0] / -1000 for c in currents]

        elif self.component_config.configuration.version == SmaInverterVersion.core2:
            power_total, power_is_nan = self.check_nan(
                self.tcp_client.read_holding_registers(40084, ModbusDataType.INT_16, unit=unit),
                self.SMA_INT16_NAN)
            power_total *= -10

            energy, energy_is_nan = self.check_nan(
                self.tcp_client.read_holding_registers(40094, ModbusDataType.UINT_32, unit=unit),
                self.SMA_UINT32_NAN, self.SMA_UINT32_NAN)
            energy *= 100

            dc_power, _ = self.check_nan(
                self.tcp_client.read_holding_registers(40101, ModbusDataType.UINT_32, unit=unit),
                self.SMA_UINT32_NAN)
            dc_power *= -100

            currents = self.tcp_client.read_holding_registers(30977, [ModbusDataType.INT_32] * 3, unit=unit)
            if all(c == self.SMA_INT32_NAN for c in currents):
                currents = None
            else:
                currents = [self.check_nan(c, self.SMA_INT32_NAN)[0] / -1000 for c in currents]

        elif self.component_config.configuration.version == SmaInverterVersion.datamanager:
            power_total, power_is_nan = self.check_nan(
                self.tcp_client.read_holding_registers(30775, ModbusDataType.INT_32, unit=unit),
                self.SMA_INT32_NAN)
            power_total *= -1

            energy, energy_is_nan = self.check_nan(
                self.tcp_client.read_holding_registers(30513, ModbusDataType.UINT_64, unit=unit),
                self.SMA_UINT64_NAN, self.SMA_UINT64_NAN)

            # Aus Kompatibilitätsgründen wird dc_power auf den Wert der AC-Wirkleistung gesetzt.
            dc_power = power_total

            # Der Data-Manager/Cluster-Controller bietet keine Modbus-Register mit Phasenströmen an.
            # Daher die Phasenströme berechnen (es wird davon ausgegangen, dass eine symmetrische
            # Erzeugung erfolgt).
            currents = [(power_total / 3 / 230)] * 3

        else:
            raise ValueError("Unbekannte Version " + str(self.component_config.configuration.version))

        # WR geht nachts in Standby und gibt einen NaN-Wert für die Leistung aus.
        # power_total ist durch check_nan() bereits 0 -- dc_power/currents ziehen hier nach.
        if power_is_nan:
            dc_power = 0
            currents = [0, 0, 0]

        if energy_is_nan:
            raise ValueError(
                f'Wechselrichter lieferte nicht plausiblen Zählerstand: {energy}. '
                'Sobald PV Ertrag vorhanden ist sollte sich dieser Wert ändern, '
                'andernfalls kann ein Defekt vorliegen.'
            )

        _, exported = self.peak_filter.check_values(power_total, None, energy)
        imported, _ = self.sim_counter.sim_count(power_total)

        inverter_state = InverterState(
            power=power_total,
            dc_power=dc_power,
            currents=currents,
            exported=exported,
            imported=imported
        )
        self.store.set(inverter_state)


component_descriptor = ComponentDescriptor(configuration_factory=SmaSunnyBoyInverterSetup)
