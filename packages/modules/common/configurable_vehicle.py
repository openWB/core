from enum import Enum
import logging
import math
import time
from typing import Optional, TypeVar, Generic, Callable
from helpermodules import timecheck

from helpermodules.pub import Pub
from dataclass_utils import asdict
from modules.common import store
from modules.common.abstract_vehicle import CalculatedSocState, GeneralVehicleConfig, VehicleUpdateData
from modules.common.component_context import SingleComponentUpdateContext
from modules.common.component_state import CarState
from modules.common.fault_state import ComponentInfo, FaultState
from modules.vehicles.common.calc_vehicle_data import calc_vehicle_data
from modules.vehicles.manual.config import ManualSoc
from modules.vehicles.mqtt.config import MqttSocSetup


T_VEHICLE_CONFIG = TypeVar("T_VEHICLE_CONFIG")

log = logging.getLogger(__name__)


class SocSource(Enum):
    API = "api"
    CP = "chargepoint"
    MANUAL = "manual"
    CALCULATION = "calculation"
    NO_UPDATE = "no_update"


class ConfigurableVehicle(Generic[T_VEHICLE_CONFIG]):
    def __init__(self,
                 vehicle_config: T_VEHICLE_CONFIG,
                 component_updater: Callable[[VehicleUpdateData], CarState],
                 vehicle: int,
                 calc_while_charging: bool = False,
                 general_config: Optional[GeneralVehicleConfig] = None,
                 calculated_soc_state: Optional[CalculatedSocState] = None,
                 initializer: Callable = lambda: None,
                 request_interval_override: Optional[Callable[[], Optional[float]]] = None) -> None:
        self.__component_updater = component_updater
        self.__request_interval_override = request_interval_override
        self.vehicle_config = vehicle_config
        self.calculated_soc_state = calculated_soc_state
        self.__initializer = initializer
        if calculated_soc_state is None:
            self.calculated_soc_state = CalculatedSocState()
        else:
            self.calculated_soc_state = calculated_soc_state
        self.general_config = general_config
        if general_config is None:
            self.general_config = GeneralVehicleConfig()
        else:
            self.general_config = general_config
        self.calc_while_charging = calc_while_charging
        self.vehicle = vehicle
        self.store = store.get_car_value_store(self.vehicle)
        self.fault_state = FaultState(ComponentInfo(self.vehicle, self.vehicle_config.name, "vehicle"))
        # nach Init auf NO_ERROR setzen, damit der Fehlerstatus beim Modulwechsel gelöscht wird
        self.fault_state.no_error()
        self.fault_state.store_error()

        try:
            self.__initializer()
        except Exception:
            log.exception(f"Initialisierung von Fahrzeug {self.vehicle_config.name} fehlgeschlagen")

    def update(self, vehicle_update_data: VehicleUpdateData):
        log.debug(f"Vehicle Instance {type(self.vehicle_config)}")
        log.debug(f"Calculated SoC-State {self.calculated_soc_state}")
        log.debug(f"Vehicle Update Data {vehicle_update_data}")
        log.debug(f"General Config {self.general_config}")
        with SingleComponentUpdateContext(self.fault_state, self.__initializer):

            if vehicle_update_data.imported is None:
                self.calculated_soc_state.last_imported = None
                Pub().pub(f"openWB/set/vehicle/{self.vehicle}/soc_module/calculated_soc_state",
                          asdict(self.calculated_soc_state))
            source = self._get_carstate_source(vehicle_update_data)
            if source == SocSource.NO_UPDATE:
                log.debug("No soc update necessary.")
                return
            car_state = self._get_carstate_by_source(vehicle_update_data, source)
            if isinstance(self.vehicle_config, MqttSocSetup) and car_state is None:
                log.debug("Mqtt uses legacy topics.")
                return
            log.debug(f"Requested start soc from {source.value}: {car_state.soc}%")
            if (vehicle_update_data.last_soc_timestamp is None or
                    vehicle_update_data.last_soc_timestamp <= car_state.soc_timestamp + 60):
                # Nur wenn der SoC neuer ist als der bisherige, diesen setzen.
                # Manche Fahrzeuge liefern in Ladepausen zwar einen SoC, aber manchmal einen alten.
                # Die Pro liefert manchmal den SoC nicht, bis nach dem Anstecken das SoC-Update getriggert wird.
                # Wenn diese dann doch noch den alten SoC liefert, darf dieser nicht verworfen werden.
                self.store.set(car_state)
            else:
                log.debug("Not updating SoC, because timestamp is older.")
            self.calculated_soc_state.last_imported = vehicle_update_data.imported
            Pub().pub(f"openWB/set/vehicle/{self.vehicle}/soc_module/calculated_soc_state",
                      asdict(self.calculated_soc_state))

    def get_request_interval_override(self) -> Optional[float]:
        """Return a module's current maximum request interval in seconds.

        None keeps the regular schedule. A positive interval can only advance
        requests and also selects the API instead of calculated/chargepoint SoC.
        The callback must be a quick, read-only lookup of module-owned state.
        Keep it and the updater in the same closure so their cache/error state
        remains shared when the SoC scheduler deep-copies this vehicle object.
        """
        interval = self.__request_interval_override() if self.__request_interval_override is not None else None
        if interval is not None and (not math.isfinite(interval) or interval <= 0):
            raise ValueError("Vehicle request interval override must be finite and greater than zero")
        return interval

    def _get_carstate_source(self, vehicle_update_data: VehicleUpdateData) -> SocSource:
        if self.get_request_interval_override() is not None:
            return SocSource.API
        # Kein SoC vom LP vorhanden oder erwünscht
        if (vehicle_update_data.soc_from_cp is None or self.general_config.use_soc_from_cp is False or
                # oder aktueller manueller SoC vorhanden (ausgelesenen SoC während der Ladung korrigieren)
                self.calculated_soc_state.manual_soc is not None):
            if isinstance(self.vehicle_config, ManualSoc):
                # Wenn ein manueller SoC gesetzt wurde, diesen als neuen Start merken.
                if self.calculated_soc_state.manual_soc is not None:
                    return SocSource.MANUAL
                else:
                    if vehicle_update_data.plug_state:
                        return SocSource.CALCULATION
                    else:
                        # Wenn nicht angesteckt ist, nichts berechnen.
                        return SocSource.NO_UPDATE
            else:
                if vehicle_update_data.charge_state and self.calc_while_charging:
                    # Wenn während dem Laden berechnet werden soll und gerade geladen wird, berechnen.
                    return SocSource.CALCULATION
                else:
                    return SocSource.API
        else:
            if self._is_soc_timestamp_valid(vehicle_update_data):
                return SocSource.CP
            else:
                # Wenn SoC vom LP nicht mehr aktuell, dann berechnen.
                return SocSource.CALCULATION

    def _get_carstate_by_source(self, vehicle_update_data: VehicleUpdateData, source: SocSource) -> CarState:
        if source == SocSource.API:
            last_soc_timestamp = vehicle_update_data.last_soc_timestamp
            plug_time = vehicle_update_data.plug_time
            soc_since_plugged = (last_soc_timestamp is not None and plug_time is not None and
                                 last_soc_timestamp >= plug_time)
            try:
                _carState = self.__component_updater(vehicle_update_data)
                if type(_carState) is CarState:
                    if _carState.warning:
                        self.fault_state.warning(_carState.warning)
                        self.fault_state.store_error()
                    _odometer = _carState.odometer
                    _now = int(time.time())
                    _diff = 0
                    if _carState.soc_timestamp:
                        _diff = int(_now - _carState.soc_timestamp)
                    if _diff > self.general_config.request_interval_charging and\
                       vehicle_update_data.plug_state and\
                       vehicle_update_data.last_soc and\
                       soc_since_plugged and\
                       vehicle_update_data.imported -\
                       (self.calculated_soc_state.last_imported or vehicle_update_data.imported) > 0:
                        _age = int(self.general_config.request_interval_charging / 60)
                        _txt1 = "Ladestand und Reichweite sind berechnet, da der von der Online-Abfrage "
                        _txt1 = _txt1 + f"gelieferte Zeitstempel mehr als {_age} min alt ist."
                        self.fault_state.warning(f"{_txt1}")
                        self.fault_state.store_error()
                        _carState = calc_vehicle_data.calc_vehicle_data(vehicle_update_data,
                                                                        self.calculated_soc_state.last_imported or
                                                                        vehicle_update_data.imported)
                        _carState.odometer = _odometer
            except Exception as e:
                if vehicle_update_data.plug_state and\
                   vehicle_update_data.last_soc and\
                   soc_since_plugged and\
                   (self.calculated_soc_state.last_imported or vehicle_update_data.imported):
                    _txt1 = "SoC FALLBACK: SoC wird berechnet, da ein Fehler bei der Abfrage aufgetreten ist:"
                    self.fault_state.warning(f"{_txt1} {e}")
                    self.fault_state.store_error()
                    _carState = calc_vehicle_data.calc_vehicle_data(vehicle_update_data,
                                                                    self.calculated_soc_state.last_imported or
                                                                    vehicle_update_data.imported)
                else:
                    if not vehicle_update_data.plug_state:
                        reason = ", weil kein Fahrzeug eingesteckt ist."
                    elif not vehicle_update_data.last_soc:
                        reason = ", weil kein SOC-Wert verfügbar ist."
                    elif last_soc_timestamp is None or plug_time is None:
                        reason = ", weil der SoC- oder Einsteckzeitpunkt fehlt."
                    elif not soc_since_plugged:
                        reason = ", da der SOC-Zeitstempel vor dem Einstecken liegt."
                    elif not (self.calculated_soc_state.last_imported or vehicle_update_data.imported):
                        reason = ", weil Daten zum Berechnen des SOC fehlen."
                    else:
                        reason = ""
                    _txt1 = "Die Berechnung vom letzten bekannten Soc ist nicht möglich"
                    raise Exception(f"Der SoC kann nicht ausgelesen werden: {e}. {_txt1}{reason}")
            return _carState
        elif source == SocSource.CALCULATION:
            _carState = calc_vehicle_data.calc_vehicle_data(vehicle_update_data,
                                                            self.calculated_soc_state.last_imported or
                                                            vehicle_update_data.imported)
            return _carState
        elif source == SocSource.CP:
            return CarState(soc=vehicle_update_data.soc_from_cp,
                            soc_timestamp=vehicle_update_data.timestamp_soc_from_cp)
        elif source == SocSource.MANUAL:
            if self.calculated_soc_state.manual_soc is not None:
                soc = self.calculated_soc_state.manual_soc
            else:
                raise ValueError("Manual soc source selected, but no manual soc set.")
            self.calculated_soc_state.manual_soc = None
            return CarState(soc)

    def _is_soc_timestamp_valid(self, vehicle_update_data: VehicleUpdateData) -> bool:
        if vehicle_update_data.timestamp_soc_from_cp:
            soc_ts = vehicle_update_data.timestamp_soc_from_cp + 60
            now_ts = timecheck.create_timestamp()
            return soc_ts > now_ts
        else:
            return False
