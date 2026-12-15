from dataclasses import dataclass, field
import datetime
import logging
import traceback
from typing import List, Optional, Tuple

from control import data
from control.chargemode import Chargemode as ChargemodeEnum
from control.chargepoint.chargepoint_state import CHARGING_STATES
from control.chargepoint.charging_type import ChargingType
from control.chargepoint.control_parameter import ControlParameter
from control.ev.ev_template import EvTemplate
from control.text import BidiState, format_next_time_charging_start
from dataclass_utils import asdict
from dataclass_utils.factories import empty_list_factory
from helpermodules.abstract_plans import Limit, limit_factory, ScheduledChargingPlan, TimeChargingPlan
from helpermodules import timecheck
log = logging.getLogger(__name__)


def get_new_charge_template() -> dict:
    ct_default = asdict(ChargeTemplateData())
    return ct_default


def get_charge_template_default() -> dict:
    ct_default = asdict(ChargeTemplateData(name="Standard-Lade-Profil"))
    return ct_default


@dataclass
class ScheduledCharging:
    plans: List[ScheduledChargingPlan] = field(default_factory=empty_list_factory, metadata={
        "topic": ""})  # Dict[int,ScheduledChargingPlan] wird bei der dict to dataclass Konvertierung nicht unterstützt


@dataclass
class TimeCharging:
    active: bool = False
    plans: List[TimeChargingPlan] = field(default_factory=empty_list_factory, metadata={
        "topic": ""})  # Dict[int, TimeChargingPlan] wird bei der dict to dataclass Konvertierung nicht unterstützt


def scheduled_charging_plan_factory() -> ScheduledChargingPlan:
    return ScheduledChargingPlan()


@dataclass
class EcoCharging:
    current: int = 6
    dc_current: float = 145
    limit: Limit = field(default_factory=limit_factory)
    max_price: float = 0.0002
    phases_to_use: int = 3


@dataclass
class InstantCharging:
    current: int = 16
    dc_current: float = 145
    limit: Limit = field(default_factory=limit_factory)
    phases_to_use: int = 3


@dataclass
class PvCharging:
    dc_min_current: float = 145
    dc_min_soc_current: float = 145
    limit: Limit = field(default_factory=limit_factory)
    min_current: int = 0
    min_soc_current: int = 10
    min_soc: int = 0
    phases_to_use: int = 0
    phases_to_use_min_soc: int = 3


def eco_charging_factory() -> EcoCharging:
    return EcoCharging()


def pv_charging_factory() -> PvCharging:
    return PvCharging()


def scheduled_charging_factory() -> ScheduledCharging:
    return ScheduledCharging()


def instant_charging_factory() -> InstantCharging:
    return InstantCharging()


@dataclass
class Chargemode:
    selected: ChargemodeEnum = ChargemodeEnum.INSTANT_CHARGING
    eco_charging: EcoCharging = field(default_factory=eco_charging_factory)
    pv_charging: PvCharging = field(default_factory=pv_charging_factory)
    scheduled_charging: ScheduledCharging = field(default_factory=scheduled_charging_factory)
    instant_charging: InstantCharging = field(default_factory=instant_charging_factory)


def time_charging_factory() -> TimeCharging:
    return TimeCharging()


def chargemode_factory() -> Chargemode:
    return Chargemode()


@dataclass
class ChargeTemplateData:
    id: int = 0
    name: str = "Lade-Profil"
    load_default: bool = False
    time_charging: TimeCharging = field(default_factory=time_charging_factory)
    chargemode: Chargemode = field(default_factory=chargemode_factory)


def charge_template_data_factory() -> ChargeTemplateData:
    return ChargeTemplateData()


@dataclass
class SelectedPlan:
    remaining_time: float = 0
    duration: float = 0
    missing_amount: float = 0
    phases: int = 1
    plan: Optional[ScheduledChargingPlan] = None
    deadline: Optional[float] = None


@dataclass
class ChargeTemplate:
    """ Klasse der Lade-Profile
    """
    data: ChargeTemplateData = field(default_factory=charge_template_data_factory, metadata={
        "topic": "set/charge_template"})

    CHARGING_PRICE_EXCEEDED = ("Der aktuelle Strompreis liegt über dem maximalen Strompreis. ")
    CHARGING_PRICE_LOW = "Laden, da der aktuelle Strompreis unter dem maximalen Strompreis liegt."

    TIME_CHARGING_NO_PLAN_CONFIGURED = "Zeitladen aktiviert, aber keine Zeitfenster konfiguriert."
    TIME_CHARGING_NO_PLAN_ACTIVE = "Kein Zeitfenster für Zeitladen aktiv."
    TIME_CHARGING_SOC_REACHED = "Das Ladeziel für das Zeitladen wurde erreicht."
    TIME_CHARGING_AMOUNT_REACHED = "Die gewünschte Energiemenge für das Zeitladen wurde geladen."
    TIME_CHARGING_CONFLICT_ACTIVE_BAT_CONTROL = ("Laden mit Zeitladen nach Speicher-SoC nicht möglich, da dies im "
                                                 "Konflikt mit der aktiven Speichersteuerung steht.")
    TIME_CHARGING_MIN_BAT_SOC_REACHED = ("Laden mit Zeitladen nach Speicher-SoC nicht möglich, da der SoC des"
                                         " Speichers unter dem minimalen SoC liegt.")

    def time_charging(self,
                      soc: Optional[float],
                      used_amount_time_charging: float,
                      charging_type: str) -> Tuple[int, ChargemodeEnum, Optional[str], Optional[str], int]:
        """ prüft, ob ein Zeitfenster aktiv ist und setzt entsprechend den Ladestrom
        """
        message = None
        sub_mode = ChargemodeEnum.STOP
        current = 0
        id = None
        phases = None
        try:
            if self.data.time_charging.plans:
                plan = timecheck.check_plans_timeframe(self.data.time_charging.plans)
                if plan is not None:
                    id = plan.id
                    phases = plan.phases_to_use
                    if plan.limit.selected == "soc" and soc is not None and soc >= plan.limit.soc:
                        # SoC-Limit erreicht
                        message = self.TIME_CHARGING_SOC_REACHED
                    elif plan.limit.selected == "amount" and used_amount_time_charging >= plan.limit.amount:
                        # Energie-Limit erreicht
                        message = self.TIME_CHARGING_AMOUNT_REACHED
                    elif plan.min_bat_soc is not None and data.data.bat_all_data.data.config.configured:
                        if data.data.bat_all_data.time_charging_min_bat_soc_allowed():
                            if data.data.bat_all_data.data.get.soc < plan.min_bat_soc:
                                message = self.TIME_CHARGING_MIN_BAT_SOC_REACHED
                            else:
                                log.debug(
                                    "Zeitladen: minimaler Speicher-SoC überschritten, Laden mit Zeitladen möglich.")
                                current = plan.current if charging_type == ChargingType.AC.value else plan.dc_current
                                sub_mode = ChargemodeEnum.TIME_CHARGING
                        else:
                            message = self.TIME_CHARGING_CONFLICT_ACTIVE_BAT_CONTROL
                    else:
                        current = plan.current if charging_type == ChargingType.AC.value else plan.dc_current
                        sub_mode = ChargemodeEnum.TIME_CHARGING
                else:
                    next_start = timecheck.get_next_timeframe_plan_start(self.data.time_charging.plans)
                    if next_start is not None:
                        message = format_next_time_charging_start(next_start)
                    else:
                        message = self.TIME_CHARGING_NO_PLAN_ACTIVE
            else:
                message = self.TIME_CHARGING_NO_PLAN_CONFIGURED
            return current, sub_mode, message, id, phases
        except Exception:
            log.exception("Fehler im ev-Modul "+str(self.data.id))
            return (0,
                    ChargemodeEnum.STOP,
                    "Keine Ladung, da da ein interner Fehler aufgetreten ist: "+traceback.format_exc(),
                    None,
                    0)

    SOC_REACHED = "Keine Ladung, da das Ladeziel bereits erreicht wurde."
    AMOUNT_REACHED = "Keine Ladung, da die Energiemenge bereits geladen wurde."
    INSTANT_CHARGING_BIDI = "Fahrzeug entlädt."

    def instant_charging(self,
                         soc: Optional[float],
                         used_amount: float,
                         charging_type: str,
                         bidi_state: BidiState) -> Tuple[int, ChargemodeEnum, Optional[str], int]:
        """ prüft, ob die Lademengenbegrenzung erreicht wurde und setzt entsprechend den Ladestrom.
        """
        message = None
        sub_mode = ChargemodeEnum.INSTANT_CHARGING
        try:
            instant_charging = self.data.chargemode.instant_charging
            phases = instant_charging.phases_to_use
            if charging_type == ChargingType.AC.value:
                current = instant_charging.current
            else:
                current = instant_charging.dc_current

            if instant_charging.limit.selected == "soc" and soc is not None and soc >= instant_charging.limit.soc:
                current = 0
                sub_mode = ChargemodeEnum.STOP
                message = self.SOC_REACHED
            elif instant_charging.limit.selected == "amount":
                if used_amount >= self.data.chargemode.instant_charging.limit.amount:
                    current = 0
                    sub_mode = ChargemodeEnum.STOP
                    message = self.AMOUNT_REACHED
            elif current < 0:
                if bidi_state == BidiState.BIDI_CAPABLE:
                    sub_mode = ChargemodeEnum.BIDI_CHARGING
                    message = self.INSTANT_CHARGING_BIDI
                else:
                    message = bidi_state.value
                    current = 0
                    sub_mode = ChargemodeEnum.STOP

            return current, sub_mode, message, phases
        except Exception:
            log.exception("Fehler im ev-Modul "+str(self.data.id))
            return (0,
                    ChargemodeEnum.STOP,
                    "Keine Ladung, da da ein interner Fehler aufgetreten ist: "+traceback.format_exc(),
                    0)

    PV_CHARGING_SOC_CHARGING = ("Ladung evtl. auch ohne PV-Überschuss, da der Mindest-SoC des Fahrzeugs noch nicht "
                                "erreicht wurde.")
    PV_CHARGING_MIN_CURRENT_CHARGING = "Ladung evtl. auch ohne PV-Überschuss, da minimaler Dauerstrom aktiv ist."

    def pv_charging(self,
                    soc: Optional[float],
                    min_current: int,
                    charging_type: str,
                    used_amount: float) -> Tuple[int, ChargemodeEnum, Optional[str], int]:
        """ prüft, ob Min-oder Max-Soc erreicht wurden und setzt entsprechend den Ladestrom.
        """
        message = None
        sub_mode = ChargemodeEnum.PV_CHARGING
        try:
            pv_charging = self.data.chargemode.pv_charging
            phases = pv_charging.phases_to_use
            min_pv_current = (pv_charging.min_current if charging_type == ChargingType.AC.value
                              else pv_charging.dc_min_current)
            if pv_charging.limit.selected == "soc" and soc is not None and soc >= pv_charging.limit.soc:
                current = 0
                sub_mode = ChargemodeEnum.STOP
                message = self.SOC_REACHED
            elif pv_charging.limit.selected == "amount" and used_amount >= pv_charging.limit.amount:
                current = 0
                sub_mode = ChargemodeEnum.STOP
                message = self.AMOUNT_REACHED
            else:
                if pv_charging.min_soc != 0 and soc is not None and soc < pv_charging.min_soc:
                    if charging_type == ChargingType.AC.value:
                        current = pv_charging.min_soc_current
                    else:
                        current = pv_charging.dc_min_soc_current
                    sub_mode = ChargemodeEnum.INSTANT_CHARGING
                    message = self.PV_CHARGING_SOC_CHARGING
                    phases = pv_charging.phases_to_use_min_soc
                elif min_pv_current == 0:
                    # nur PV; Ampere darf nicht 0 sein, wenn geladen werden soll
                    current = min_current
                    sub_mode = ChargemodeEnum.PV_CHARGING
                else:
                    # Min PV
                    current = min_pv_current
                    sub_mode = ChargemodeEnum.INSTANT_CHARGING
                    message = self.PV_CHARGING_MIN_CURRENT_CHARGING
            return current, sub_mode, message, phases
        except Exception:
            log.exception("Fehler im ev-Modul "+str(self.data.id))
            return (0,
                    ChargemodeEnum.STOP,
                    "Keine Ladung, da ein interner Fehler aufgetreten ist: "+traceback.format_exc(),
                    1)

    def eco_charging(self,
                     soc: Optional[float],
                     control_parameter: ControlParameter,
                     charging_type: str,
                     used_amount: float,
                     max_phases_hw: int) -> Tuple[int, ChargemodeEnum, Optional[str], int]:
        """ prüft, ob Min-oder Max-Soc erreicht wurden und setzt entsprechend den Ladestrom.
        """
        message = None
        sub_mode = ChargemodeEnum.PV_CHARGING
        try:
            eco_charging = self.data.chargemode.eco_charging
            phases = eco_charging.phases_to_use
            current = eco_charging.current if charging_type == ChargingType.AC.value else eco_charging.dc_current

            if eco_charging.limit.selected == "soc" and soc is not None and soc >= eco_charging.limit.soc:
                current = 0
                sub_mode = ChargemodeEnum.STOP
                message = self.SOC_REACHED
            elif eco_charging.limit.selected == "amount" and used_amount >= eco_charging.limit.amount:
                current = 0
                sub_mode = ChargemodeEnum.STOP
                message = self.AMOUNT_REACHED
            elif data.data.optional_data.data.electricity_pricing.controllable:
                if data.data.optional_data.ep_is_charging_allowed_price_threshold(eco_charging.max_price):
                    sub_mode = ChargemodeEnum.INSTANT_CHARGING
                    message = self.CHARGING_PRICE_LOW
                    phases = max_phases_hw
                else:
                    current = control_parameter.min_current
                    message = self.CHARGING_PRICE_EXCEEDED
                    if control_parameter.state in CHARGING_STATES:
                        message += "Lädt mit Überschuss. "
            else:
                current = control_parameter.min_current
            return current, sub_mode, message, phases
        except Exception:
            log.exception("Fehler im ev-Modul "+str(self.data.id))
            return (0,
                    ChargemodeEnum.STOP,
                    "Keine Ladung, da ein interner Fehler aufgetreten ist: "+traceback.format_exc(),
                    0)

    BUFFER_AFTER_END_TIME = -1200  # nach mehr als 20 Min Überschreitung wird der Termin als verpasst angesehen
    BUFFER_START_EARLIER = 600  # 10 Min vor dem geplanten Start kann begonnen werden
    # Eine begonnene Zielladung läuft weiter, bis die Restzeit 10 Min über dem Startfenster liegt (Hysterese)
    BUFFER_KEEP_CHARGING = 600

    def _find_recent_plan(self,
                          plans: List[ScheduledChargingPlan],
                          soc: float,
                          ev_template: EvTemplate,
                          used_amount: float,
                          max_hw_phases: int,
                          phase_switch_supported: bool,
                          charging_type: str,
                          control_parameter: ControlParameter,
                          soc_request_interval_offset: int,
                          hw_bidi: bool):
        plans_diff_end_date = []
        for p in plans:
            if p.active:
                if p.limit.selected == "soc" and soc is None:
                    raise ValueError("Um Zielladen mit SoC-Ziel nutzen zu können, bitte ein SoC-Modul konfigurieren "
                                     f"oder im Plan {p.name} als Begrenzung Energie einstellen.")
                try:
                    plans_diff_end_date.append(
                        {p.id: timecheck.check_end_time_with_deadline(p, self.BUFFER_AFTER_END_TIME)})
                    log.debug(f"Verbleibende Zeit bis zum Zieltermin [s]: {plans_diff_end_date}")
                except Exception:
                    log.exception("Fehler im ev-Modul "+str(self.data.id))
        if plans_diff_end_date:
            # ermittle den Key vom kleinsten value in plans_diff_end_date
            filtered_plans = [d for d in plans_diff_end_date if list(d.values())[0][0] is not None]
            if filtered_plans:
                sorted_plans = sorted(filtered_plans, key=lambda x: list(x.values())[0][0])
                for plan in sorted_plans:
                    if self.BUFFER_AFTER_END_TIME < list(plan.values())[0][0]:
                        plan_dict = plan
                        break
                else:
                    return None
                plan_id = list(plan_dict.keys())[0]
                plan_end_time, deadline = list(plan_dict.values())[0]

                for p in plans:
                    if p.id == plan_id:
                        plan = p

                remaining_time, missing_amount, phases, duration = self._calc_remaining_time(
                    plan, plan_end_time, soc, ev_template, used_amount, max_hw_phases, phase_switch_supported,
                    charging_type, control_parameter.phases, soc_request_interval_offset, hw_bidi)

                return SelectedPlan(remaining_time=remaining_time,
                                    duration=duration,
                                    missing_amount=missing_amount,
                                    phases=phases,
                                    plan=plan,
                                    deadline=deadline)
            else:
                return None

    def scheduled_charging(self,
                           soc: float,
                           ev_template: EvTemplate,
                           used_amount: float,
                           max_hw_phases: int,
                           phase_switch_supported: bool,
                           charging_type: str,
                           control_parameter: ControlParameter,
                           soc_request_interval_offset: int,
                           bidi_state: BidiState,
                           charge_state: bool) -> Optional[SelectedPlan]:
        if bidi_state == BidiState.BIDI_CAPABLE and soc is None:
            raise Exception("Für den Lademodis Bidi ist zwingend ein SoC-Modul erforderlich. Soll der "
                            "SoC ausschließlich aus dem Fahrzeug ausgelesen werden, bitte auf "
                            "manuellen SoC mit Auslesung aus dem Fahrzeug umstellen.")
        plan_data = self._find_recent_plan(self.data.chargemode.scheduled_charging.plans,
                                           soc,
                                           ev_template,
                                           used_amount,
                                           max_hw_phases,
                                           phase_switch_supported,
                                           charging_type,
                                           control_parameter,
                                           soc_request_interval_offset,
                                           bidi_state)
        # Nur Sofortladen desselben Zielladen-Plans aus dem vorherigen Zyklus zählt, nicht das eines anderen Plans.
        instant_charging_before = (control_parameter.submode == ChargemodeEnum.INSTANT_CHARGING and
                                   control_parameter.chargemode == ChargemodeEnum.SCHEDULED_CHARGING and
                                   plan_data is not None and control_parameter.current_plan == plan_data.plan.id)
        if plan_data:
            control_parameter.current_plan = plan_data.plan.id
        else:
            control_parameter.current_plan = None
        return self.scheduled_charging_calc_current(
            plan_data,
            soc,
            used_amount,
            max_hw_phases,
            control_parameter.phases,
            control_parameter.min_current,
            soc_request_interval_offset,
            charging_type,
            ev_template,
            bidi_state,
            charge_state,
            instant_charging_before)

    def _calc_remaining_time(self,
                             plan: ScheduledChargingPlan,
                             plan_end_time: float,
                             soc: Optional[float],
                             ev_template: EvTemplate,
                             used_amount: float,
                             max_hw_phases: int,
                             phase_switch_supported: bool,
                             charging_type: str,
                             control_parameter_phases: int,
                             soc_request_interval_offset: int,
                             bidi_state: BidiState) -> Tuple[float, float, int, float]:
        bidi = bidi_state == BidiState.BIDI_CAPABLE and plan.bidi_charging_enabled
        battery_capacity = ev_template.data.battery_capacity
        efficiency = ev_template.data.efficiency

        def calc_for_phases(phases_to_use: int) -> Tuple[float, float]:
            return self._calculate_duration(
                plan,
                soc,
                battery_capacity,
                efficiency,
                used_amount,
                phases_to_use,
                charging_type,
                ev_template,
                bidi)

        if bidi:
            duration, missing_amount = calc_for_phases(control_parameter_phases)
            remaining_time = plan_end_time - duration
            phases = control_parameter_phases
        elif plan.phases_to_use == 0:
            if max_hw_phases == 1:
                duration, missing_amount = calc_for_phases(1)
                remaining_time = plan_end_time - duration
                phases = 1
            elif phase_switch_supported is False:
                duration, missing_amount = calc_for_phases(control_parameter_phases)
                phases = control_parameter_phases
                remaining_time = plan_end_time - duration
            elif plan.et_active:
                duration, missing_amount = calc_for_phases(max_hw_phases)
                phases = max_hw_phases
                remaining_time = plan_end_time - duration
            else:
                duration_3p, missing_amount = calc_for_phases(max_hw_phases)
                remaining_time_3p = plan_end_time - duration_3p
                duration_1p, missing_amount = calc_for_phases(1)
                remaining_time_1p = plan_end_time - duration_1p
                # Kurz vor dem nächsten Abfragen des SoC, wenn noch der alte SoC da ist, kann es sein, dass die Zeit
                # für 1p nicht mehr reicht, weil die Regelung den neuen SoC noch nicht kennt.
                if remaining_time_1p - (soc_request_interval_offset if plan.limit.selected == "soc" else 0) < 0:
                    # Zeit reicht nicht mehr für einphasiges Laden
                    remaining_time = remaining_time_3p
                    duration = duration_3p
                    phases = max_hw_phases
                else:
                    remaining_time = remaining_time_1p
                    duration = duration_1p
                    phases = 1
                log.debug(f"Dauer 1p: {duration_1p}, Dauer 3p: {duration_3p}")
        elif plan.phases_to_use == 3 or plan.phases_to_use == 1:
            phases = min(plan.phases_to_use, max_hw_phases)
            duration, missing_amount = calc_for_phases(phases)
            remaining_time = plan_end_time - duration

        log.debug(f"Verbleibende Zeit bis zum Ladestart [s]:{remaining_time}, Dauer [h]: {duration/3600}")
        return remaining_time, missing_amount, phases, duration

    def _calculate_duration(self,
                            plan: ScheduledChargingPlan,
                            soc: Optional[float],
                            battery_capacity: float,
                            efficiency: float,
                            used_amount: float,
                            phases: int,
                            charging_type: str,
                            ev_template: EvTemplate,
                            bidi: bool) -> Tuple[float, float]:

        if plan.limit.selected == "soc":
            if soc is not None:
                missing_amount = ((plan.limit.soc_scheduled - soc) / 100) * battery_capacity / (efficiency / 100)
            else:
                raise ValueError("Um Zielladen mit SoC-Ziel nutzen zu können, bitte ein SoC-Modul konfigurieren.")
        else:
            missing_amount = plan.limit.amount - used_amount
        if bidi:
            duration = missing_amount/plan.bidi_power * 3600
        else:
            current = plan.current if charging_type == ChargingType.AC.value else plan.dc_current
            current = max(current, ev_template.data.min_current if charging_type ==
                          ChargingType.AC.value else ev_template.data.dc_min_current)
            duration = missing_amount/(current * phases*230) * 3600
        return duration, missing_amount

    SCHEDULED_REACHED_MAX_SOC = ("Zielladen ausstehend, da noch Zeit bis zum Zieltermin ist. "
                                 "Kein Zielladen mit Überschuss, da das SoC-Limit für Überschuss-Laden " +
                                 "erreicht wurde. ")
    SCHEDULED_CHARGING_REACHED_MAX_AND_LIMIT_SOC = (
        "Zielladen abgeschlossen, da das Limit für Fahrzeug Laden mit Überschuss (SoC-Limit)"
        " sowie der Fahrzeug-SoC (Ziel-SoC) bereits erreicht wurde. ")
    SCHEDULED_CHARGING_REACHED_AMOUNT = "Zielladen abgeschlossen, da die Energiemenge bereits erreicht wurde. "
    SCHEDULED_CHARGING_REACHED_SCHEDULED_SOC = ("Falls vorhanden wird mit EVU-Überschuss geladen, da der Ziel-Soc "
                                                "für Zielladen bereits erreicht wurde. ")
    SCHEDULED_CHARGING_BIDI = ("Der Ziel-Soc für Zielladen wurde bereits erreicht. Das Auto wird "
                               "bidirektional ge-/entladen, sodass möglichst weder Bezug noch "
                               "Einspeisung erfolgt. ")
    SCHEDULED_CHARGING_NO_PLANS_CONFIGURED = "Kein Zielladen, da keine Ziel-Termine konfiguriert sind."
    SCHEDULED_CHARGING_NO_DATE_PENDING = "Kein Zielladen, da kein Ziel-Termin ansteht. "
    SCHEDULED_CHARGING_MISSING_DEADLINE = "Kein Zielladen, da der Zieltermin für die Preisplanung fehlt."
    SCHEDULED_CHARGING_USE_PV = "Zielladen startet {}. Falls vorhanden, wird mit Überschuss geladen. "
    SCHEDULED_CHARGING_MAX_CURRENT = "Zielladen mit {}A. Der Ladestrom wurde erhöht, um das Ziel zu erreichen. "
    SCHEDULED_CHARGING_LIMITED_BY_SOC = 'einen SoC von {}%'
    SCHEDULED_CHARGING_LIMITED_BY_AMOUNT = '{}kWh geladene Energie'
    SCHEDULED_CHARGING_IN_TIME = ('Zielladen mit mindestens {}A, um {} um {} zu erreichen. Falls vorhanden wird '
                                  'zusätzlich EVU-Überschuss geladen. ')
    SCHEDULED_CHARGING_CHEAP_HOUR = "Zielladen, da ein günstiger Zeitpunkt zum preisbasierten Laden ist. {}"
    SCHEDULED_CHARGING_EXPENSIVE_HOUR = (
        "Zielladen ausstehend, da jetzt kein günstiger Zeitpunkt zum preisbasierten "
        "Laden ist. {} Falls vorhanden, wird mit Überschuss geladen. ")
    SCHEDULED_CHARGING_EXPENSIVE_HOUR_REACHED_MAX_SOC = (
        "Zielladen ausstehend, da jetzt kein günstiger Zeitpunkt zum preisbasierten "
        "Laden ist. {} " +
        "Kein Zielladen mit Überschuss, da das SoC-Limit für Überschuss-Laden erreicht wurde.")

    def scheduled_charging_calc_current(self,
                                        selected_plan: Optional[SelectedPlan],
                                        soc: int,
                                        used_amount: float,
                                        max_phases_hw: int,
                                        control_parameter_phases: int,
                                        min_current: int,
                                        soc_request_interval_offset: int,
                                        charging_type: str,
                                        ev_template: EvTemplate,
                                        bidi_state: BidiState,
                                        charge_state: bool,
                                        instant_charging_before: bool) -> Tuple[float, ChargemodeEnum, str, int]:
        current = 0
        submode = ChargemodeEnum.STOP
        if selected_plan is None:
            if len(self.data.chargemode.scheduled_charging.plans) == 0:
                return current, submode, self.SCHEDULED_CHARGING_NO_PLANS_CONFIGURED, control_parameter_phases
            else:
                return current, submode, self.SCHEDULED_CHARGING_NO_DATE_PENDING, control_parameter_phases
        plan = selected_plan.plan
        limit = plan.limit
        phases = selected_plan.phases
        if charging_type == ChargingType.AC.value:
            plan_current = plan.current
            max_current = ev_template.data.max_current_multi_phases
        else:
            plan_current = plan.dc_current
            max_current = ev_template.data.dc_max_current
        if plan.limit.selected != "soc" or charge_state is False:
            # das Abfrageintervall nur einbeziehen, wenn die Ladung bereits gestartet wurde und
            # SoC-basiertes Laden aktiv ist, sonst wird einfach alles
            # um das Abfrageintervall früher gestartet, und nicht die Pufferzeit um das Abfrageintervall erhöht.
            soc_request_interval_offset = 0
        start_window = self.BUFFER_START_EARLIER + soc_request_interval_offset
        if instant_charging_before and not plan.et_active:
            # Mit jeder SoC-Aktualisierung verkürzt sich die berechnete Ladedauer und die Restzeit springt nach oben.
            # Ohne Hysterese würde die Ladung dadurch nach dem Start wieder auf Überschussladen zurückfallen,
            # stoppen und bei der Rückkehr eine Phasenumschaltung auslösen.
            # Mit dynamischem Tarif entscheidet weiterhin allein der Preis, wann geladen wird.
            start_window += self.BUFFER_KEEP_CHARGING
        log.debug("Verwendeter Plan: "+str(plan.name))
        if (limit.selected == "soc" and
            (soc > limit.soc_limit if (plan.bidi_charging_enabled and bidi_state == BidiState.BIDI_CAPABLE)
             else soc >= limit.soc_limit) and
                soc >= limit.soc_scheduled):
            message = self.SCHEDULED_CHARGING_REACHED_MAX_AND_LIMIT_SOC
        elif limit.selected == "soc" and limit.soc_scheduled <= soc <= limit.soc_limit:
            if plan.bidi_charging_enabled and bidi_state == BidiState.BIDI_CAPABLE:
                message = self.SCHEDULED_CHARGING_BIDI
                current = min_current
                submode = ChargemodeEnum.BIDI_CHARGING
                phases = control_parameter_phases
            else:
                message = self.SCHEDULED_CHARGING_REACHED_SCHEDULED_SOC
                if plan.bidi_charging_enabled and bidi_state != BidiState.BIDI_CAPABLE:
                    message += bidi_state.value
                current = min_current
                submode = ChargemodeEnum.PV_CHARGING
                # bei Überschuss-Laden mit der Phasenzahl aus den control_parameter laden,
                # um die Umschaltung zu berücksichtigen.
                phases = plan.phases_to_use_pv
        elif limit.selected == "amount" and used_amount >= limit.amount:
            message = self.SCHEDULED_CHARGING_REACHED_AMOUNT
        elif 0 - soc_request_interval_offset < selected_plan.remaining_time < start_window:
            # Wenn der SoC ein paar Minuten alt ist, kann der Termin trotzdem gehalten werden.
            # Zielladen kann nicht genauer arbeiten, als das Abfrageintervall vom SoC.
            # 5 Min vor spätestem Ladestart
            if limit.selected == "soc":
                limit_string = self.SCHEDULED_CHARGING_LIMITED_BY_SOC.format(limit.soc_scheduled)
            else:
                limit_string = self.SCHEDULED_CHARGING_LIMITED_BY_AMOUNT.format(limit.amount/1000)
            message = self.SCHEDULED_CHARGING_IN_TIME.format(plan_current, limit_string, plan.time)
            current = plan_current
            submode = ChargemodeEnum.INSTANT_CHARGING
        # weniger als die berechnete Zeit verfügbar
        elif selected_plan.remaining_time <= 0 - soc_request_interval_offset:
            if selected_plan.duration + selected_plan.remaining_time < 0:
                current = max_current
            else:
                current = min(selected_plan.missing_amount/((selected_plan.duration + selected_plan.remaining_time) /
                              3600)/(phases*230), max_current)
            message = self.SCHEDULED_CHARGING_MAX_CURRENT.format(round(current, 2))
            submode = ChargemodeEnum.INSTANT_CHARGING
        else:
            # Wenn dynamische Tarife aktiv sind, prüfen, ob jetzt ein günstiger Zeitpunkt zum Laden
            # ist.
            if plan.et_active:
                if selected_plan.deadline is None:
                    log.error("Ladeprofil %s, Plan %s: %s", self.data.id, plan.id,
                              self.SCHEDULED_CHARGING_MISSING_DEADLINE)
                    return 0, ChargemodeEnum.STOP, self.SCHEDULED_CHARGING_MISSING_DEADLINE, phases

                def get_hours_message() -> str:
                    def end_of_today_timestamp() -> int:
                        return datetime.datetime.now().replace(
                            hour=23, minute=59, second=59, microsecond=999000).timestamp()

                    def is_loading_hour(hour: int) -> bool:
                        return data.data.optional_data.ep_is_charging_allowed_hours_list(hour)

                    def convert_loading_hours_to_string(hour_list: List[int]) -> str:
                        if 1 < len(hour_list):
                            times_string = ", ".join(hour.strftime('%-H:%M') for hour in hour_list[:-1])
                            return times_string + " und " + hour_list[-1].strftime('%-H:%M')
                        else:
                            return ", ".join(hour.strftime('%-H:%M') for hour in hour_list)
                    midnight = end_of_today_timestamp()
                    loading_times_today = [datetime.datetime.fromtimestamp(hour)
                                           for hour in sorted(hour_list) if hour <= midnight]
                    loading_times_today = (loading_times_today[1:]
                                           if is_loading_hour(hour_list) else loading_times_today)
                    loading_times_tomorrow = [datetime.datetime.fromtimestamp(hour)
                                              for hour in sorted(hour_list) if hour > midnight]

                    parts = []

                    if is_loading_hour(hour_list):
                        parts.append("jetzt")

                    if 0 < len(loading_times_today):
                        if parts:
                            parts.append(" und ")
                        parts.append(f"heute {convert_loading_hours_to_string(loading_times_today)}")

                    if 0 < len(loading_times_tomorrow):
                        if parts:
                            parts.append(" sowie ")
                        parts.append(f"morgen {convert_loading_hours_to_string(loading_times_tomorrow)}")

                    loading_message = "Geladen wird " + "".join(parts)
                    return loading_message + '.'

                hour_list = data.data.optional_data.ep_get_loading_hours({
                    "deadline": selected_plan.deadline,
                    "chargeDuration": selected_plan.duration,
                })

                log.debug(f"Günstige Ladezeiten: {hour_list}")
                if data.data.optional_data.ep_is_charging_allowed_hours_list(hour_list):
                    message = self.SCHEDULED_CHARGING_CHEAP_HOUR.format(get_hours_message())
                    current = plan_current
                    phases = max_phases_hw if plan.phases_to_use == 0 else plan.phases_to_use
                    submode = ChargemodeEnum.INSTANT_CHARGING
                elif ((limit.selected == "soc" and soc <= limit.soc_limit) or
                      (limit.selected == "amount" and used_amount < limit.amount)):
                    message = self.SCHEDULED_CHARGING_EXPENSIVE_HOUR.format(get_hours_message())
                    current = min_current
                    submode = ChargemodeEnum.PV_CHARGING
                    phases = plan.phases_to_use_pv
                else:
                    message = self.SCHEDULED_CHARGING_EXPENSIVE_HOUR_REACHED_MAX_SOC.format(get_hours_message())
            else:
                # Wenn SoC-Limit erreicht wurde, soll nicht mehr mit Überschuss geladen werden
                if limit.selected == "soc" and soc >= limit.soc_limit:
                    message = self.SCHEDULED_REACHED_MAX_SOC
                else:
                    now = datetime.datetime.today()
                    start_time = now + datetime.timedelta(seconds=selected_plan.remaining_time)
                    if start_time.year == now.year and start_time.month == now.month and start_time.day == now.day:
                        message = self.SCHEDULED_CHARGING_USE_PV.format(
                            f"um {start_time.strftime('%-H:%M')} Uhr")
                    else:
                        message = self.SCHEDULED_CHARGING_USE_PV.format(
                            f"am {start_time.strftime('%d.%m')} um {start_time.strftime('%-H:%M')} Uhr")
                    current = min_current
                    submode = ChargemodeEnum.PV_CHARGING
                    phases = plan.phases_to_use_pv
        return current, submode, message, phases

    def stop(self) -> Tuple[int, ChargemodeEnum, str]:
        return 0, ChargemodeEnum.STOP, "Keine Ladung, da der Lademodus Stop aktiv ist."

    def bidi_charging_allowed(self, selected_plan: int, soc: float):
        # Wenn über den Limit-SoC geladen wurde, darf nur noch bidirektional entladen werden.
        for plan in self.data.chargemode.scheduled_charging.plans:
            if plan.id == selected_plan:
                return soc < plan.limit.soc_limit
