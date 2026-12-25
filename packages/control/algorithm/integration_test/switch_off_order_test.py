from typing import Dict, Tuple
from unittest.mock import Mock

import pytest

from control import data, loadmanagement
from control.algorithm.algorithm import Algorithm
from control.algorithm.integration_test.pv_charging_test import (  # noqa: F401
    all_cp_charging_3p, all_cp_pv_charging_3p)
from control.chargemode import Chargemode
from control.chargepoint.chargepoint_state import ChargepointState
from control.consumer.consumer import Consumer
from helpermodules import timecheck

# Verbraucher-Nummer -> maximale Leistung in W (einphasig)
CONSUMER_POWER = {7: 3680, 8: 2300, 9: 690}


def _setup(order: Tuple[int, ...], evu_power: float, state: ChargepointState) -> None:
    data.data.cp_data = {}
    data.data.consumer_data.clear()
    data.data.counter_all_data.data.get.hierarchy[0]["children"] = [
        {"id": n, "type": "consumer", "children": []} for n in order]
    data.data.counter_all_data.data.get.loadmanagement_prios = [{"type": "consumer", "id": n} for n in order]
    counter = data.data.counter_data["counter0"]
    counter.data.get.power = evu_power
    counter.data.get.currents = [0, 0, 0]
    counter.data.get.voltages = [230]*3
    counter.data.config.max_total_power = 22000
    counter.data.set.raw_power_left = 22000 - evu_power
    counter.data.set.reserved_surplus = 0
    counter.data.set.released_surplus = 0
    for n in order:
        power = CONSUMER_POWER[n]
        current = power / 230
        consumer = Consumer(n)
        data.data.consumer_data[f"consumer{n}"] = consumer
        consumer.data.get.voltages = [230]*3
        consumer.data.get.charge_state = True
        consumer.data.get.currents = [current, 0, 0]
        consumer.data.get.power = power
        consumer.data.config.max_power = power
        consumer.data.config.connected_phases = 1
        consumer.data.set.current = current
        consumer.data.set.current_prev = current
        consumer.data.set.required_power = power
        consumer.data.set.switch_interval_elapsed = True
        control_parameter = consumer.data.control_parameter
        control_parameter.chargemode = Chargemode.PV_CHARGING
        control_parameter.submode = Chargemode.PV_CHARGING
        control_parameter.phases = 1
        control_parameter.min_current = 0.5
        control_parameter.required_current = current
        control_parameter.required_currents = [current, 0, 0]
        control_parameter.state = state
        if state == ChargepointState.SWITCH_OFF_DELAY:
            control_parameter.timestamp_switch_on_off = timecheck.create_timestamp()
            counter.data.set.released_surplus += power
        else:
            control_parameter.timestamp_switch_on_off = None


def _in_off_delay(order: Tuple[int, ...]) -> Dict[int, bool]:
    return {n: data.data.consumer_data[f"consumer{n}"].data.control_parameter.state ==
            ChargepointState.SWITCH_OFF_DELAY for n in order}


@pytest.mark.parametrize(
    "order, evu_power, expected_in_delay",
    [
        pytest.param((7, 8, 9), 500, {7: False, 8: False, 9: True}, id="lowest prio first, 7-8-9"),
        pytest.param((9, 8, 7), 500, {9: False, 8: False, 7: True}, id="lowest prio first, 9-8-7"),
        pytest.param((7, 8, 9), 1000, {7: False, 8: True, 9: True}, id="several small instead of the top one"),
        pytest.param((7, 8, 9), 3000, {7: True, 8: True, 9: True}, id="all if needed"),
    ])
def test_switch_off_delay_starts_with_lowest_priority(order, evu_power, expected_in_delay):
    # setup
    _setup(order, evu_power, ChargepointState.CHARGING_ALLOWED)

    # execution
    Algorithm().calc_current()

    # evaluation
    assert _in_off_delay(order) == expected_in_delay


@pytest.mark.parametrize(
    "evu_power, expected_in_delay",
    [
        pytest.param(200, {7: False, 8: False, 9: True}, id="deficit 200W"),
        pytest.param(1000, {7: False, 8: True, 9: False}, id="deficit 1000W"),
        pytest.param(2500, {7: False, 8: True, 9: True}, id="deficit 2500W"),
    ])
def test_switch_off_delay_cancelled_from_top_priority(evu_power, expected_in_delay):
    """Sind bereits mehrere Verbraucher in der Abschaltverzögerung und wird der Fehlbetrag kleiner, muss die
    Verzögerung des Verbrauchers mit der höchsten Priorität zuerst aufgehoben werden."""
    # setup
    order = (7, 8, 9)
    _setup(order, evu_power, ChargepointState.SWITCH_OFF_DELAY)

    # execution
    Algorithm().calc_current()

    # evaluation
    assert _in_off_delay(order) == expected_in_delay


@pytest.mark.parametrize(
    "already_delayed, power, expected_in_delay",
    [
        pytest.param(False, 8200, {"cp3": False, "cp4": True, "cp5": True, "consumer7": True}, id="start, 8200W"),
        pytest.param(False, 4000, {"cp3": False, "cp4": False, "cp5": True, "consumer7": True}, id="start, 4000W"),
        pytest.param(True, 8200, {"cp3": False, "cp4": True, "cp5": True, "consumer7": False}, id="cancel, 8200W"),
        pytest.param(True, 5000, {"cp3": False, "cp4": True, "cp5": True, "consumer7": False}, id="cancel, 5000W"),
        pytest.param(True, 2000, {"cp3": False, "cp4": False, "cp5": True, "consumer7": False}, id="cancel, 2000W"),
    ])
def test_switch_off_delay_order_vehicles_and_consumer(already_delayed, power, expected_in_delay,
                                                      all_cp_pv_charging_3p, all_cp_charging_3p,  # noqa: F811
                                                      monkeypatch):
    """Fahrzeuge und Verbraucher in einer Gruppe: neue Abschaltverzögerungen beginnen bei der niedrigsten
    Priorität, bestehende werden von der höchsten Priorität an aufgehoben."""
    # setup
    monkeypatch.setattr(loadmanagement, "get_component_name_by_id", Mock(return_value="Garage"))
    counter0 = data.data.counter_data["counter0"]
    counter0.data.get.power = power
    counter0.data.set.raw_power_left = 20815
    counter0.data.set.raw_currents_left = [40]*3
    data.data.counter_data["counter6"].data.set.raw_currents_left = [16]*3
    for i in range(3, 6):
        data.data.cp_data[f"cp{i}"].data.set.charge_template.data.chargemode.pv_charging.phases_to_use = 1
        data.data.cp_data[f"cp{i}"].data.control_parameter.template_phases = 1
    loads = {f"cp{i}": data.data.cp_data[f"cp{i}"] for i in range(3, 6)}
    loads["consumer7"] = data.data.consumer_data["consumer7"]
    if already_delayed:
        for load in loads.values():
            load.data.control_parameter.state = ChargepointState.SWITCH_OFF_DELAY
            load.data.control_parameter.timestamp_switch_on_off = timecheck.create_timestamp()
        counter0.data.set.released_surplus = sum(load.data.set.required_power for load in loads.values())

    # execution
    Algorithm().calc_current()

    # evaluation
    assert {name: load.data.control_parameter.state == ChargepointState.SWITCH_OFF_DELAY
            for name, load in loads.items()} == expected_in_delay


@pytest.mark.parametrize("order", [(7, 8, 9), (9, 8, 7)])
def test_switch_on_timers_processed_from_top_priority(order, monkeypatch):
    """Die Einschaltverzögerungen werden weiter von der höchsten Priorität an abgearbeitet, da die Reihenfolge
    die freigegebene Reservierung und damit die Entscheidung über die Phasen beeinflusst."""
    # setup
    _setup(order, -5000, ChargepointState.SWITCH_ON_DELAY)
    processed = []
    monkeypatch.setattr(data.data.counter_all_data.get_evu_counter(), "switch_on_timer_expired",
                        lambda load: processed.append(load.num))

    # execution
    Algorithm().calc_current()

    # evaluation
    assert processed == list(order)
