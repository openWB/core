import pytest

from control import data, loadmanagement
from control.algorithm import common
from control.algorithm.additional_current import AdditionalCurrent
from control.algorithm.algorithm import Algorithm
from control.algorithm.surplus_controlled import SurplusControlled
from control.chargemode import Chargemode
from control.chargepoint.chargepoint_state import ChargepointState


@pytest.mark.parametrize("mode", [Chargemode.INSTANT_CHARGING, Chargemode.PV_CHARGING])
@pytest.mark.parametrize("garage_current_before", [6, 24])
@pytest.mark.parametrize("limit", [8000, 0])
def test_local_import_power_limit_is_shared_only_by_loads_behind_meter(mode, garage_current_before, limit, monkeypatch):
    monkeypatch.setattr(loadmanagement, "get_component_name_by_id", lambda num: f"counter{num}")
    data.data.counter_all_data.data.config.consider_less_charging = True
    grid = data.data.counter_data["counter0"]
    garage = data.data.counter_data["counter6"]
    grid.data.get.power = -15000
    grid.data.get.currents = [0]*3
    grid.data.config.max_currents = [63]*3
    garage.data.config.max_total_power = limit
    # Bei 0 kW darf nur der Überschuss der lokalen PV zum Laden genutzt werden.
    other_power = 2000 if limit else -6000
    garage.data.get.power = other_power + 2 * garage_current_before * 230
    garage.data.get.currents = [0]*3
    garage.data.config.max_currents = [35]*3

    for cp in data.data.cp_data.values():
        measured_current = 12 if cp.num == 3 else garage_current_before
        cp.data.get.voltages = [230]*3
        cp.data.get.charge_state = True
        cp.data.get.currents = [measured_current, 0, 0]
        cp.data.get.power = measured_current * 230
        cp.data.control_parameter.chargemode = mode
        cp.data.control_parameter.submode = mode
        cp.data.control_parameter.state = ChargepointState.CHARGING_ALLOWED
        cp.data.control_parameter.min_current = 6
        cp.data.control_parameter.required_current = 16
        cp.data.control_parameter.required_currents = [16, 0, 0]
        cp.data.control_parameter.phases = 1
        cp.data.set.charging_ev_data.ev_template.data.max_current_single_phase = 16
        cp.data.set.charging_ev_data.ev_template.data.nominal_difference = 0
        cp.data.set.current_prev = 16
        cp.chargemode_changed = False

    grid.setup_counter()
    garage.setup_counter()
    Algorithm().calc_current()

    assert data.data.cp_data["cp3"].data.set.current == 16
    garage_current = sum(data.data.cp_data[key].data.set.current for key in ("cp4", "cp5"))
    assert 2 * 6 < garage_current <= 6000 / 230 + 1e-9
    if mode == Chargemode.INSTANT_CHARGING or garage_current_before == 24:
        assert garage_current * 230 == pytest.approx(6000)


@pytest.mark.parametrize("consider_less_charging, accounted_current", [(False, 6), (True, 10)])
def test_local_import_budget_accounts_for_current_like_grid_meter(consider_less_charging, accounted_current):
    data.data.counter_all_data.data.config.consider_less_charging = consider_less_charging
    grid = data.data.counter_data["counter0"]
    garage = data.data.counter_data["counter6"]
    garage.data.config.max_total_power = 8000
    grid.data.set.raw_power_left = garage.data.set.raw_power_left = 8000
    cp = data.data.cp_data["cp4"]
    cp.data.get.currents = [6, 0, 0]
    cp.data.get.voltages = [230]*3
    cp.data.control_parameter.required_currents = [10, 0, 0]
    cp.data.set.current_prev = 10

    common.set_current_counterdiff(0, 10, cp)

    assert cp.data.set.current == 10
    assert grid.data.set.raw_power_left == garage.data.set.raw_power_left == 8000 - accounted_current * 230


@pytest.mark.parametrize("meter, fallback, expected", [
    ("counter6", 0, 0), ("counter6", 6000, 6000), ("counter6", 10000, 8000), ("counter0", 10000, 10000),
])
def test_power_budgets_on_meter_failure(meter, fallback, expected):
    counter = data.data.counter_data[meter]
    counter.data.config.max_total_power = 8000
    counter.data.config.max_power_errorcase = fallback

    counter._set_power_left(False)

    assert counter.data.set.raw_power_left == expected
    assert counter.data.set.raw_exported_power_left == expected


@pytest.mark.parametrize("phases", [1, 2, 3])
@pytest.mark.parametrize("consider_less_charging", [False, True])
def test_surplus_preserves_previous_allocation_across_counter_levels(phases, consider_less_charging, monkeypatch):
    """Previously allocated current must not consume surplus again at each counter."""
    monkeypatch.setattr(loadmanagement, "get_component_name_by_id", lambda num: f"counter{num}")
    data.data.counter_all_data.data.config.consider_less_charging = consider_less_charging
    for counter in data.data.counter_data.values():
        counter.data.set.raw_currents_left = [100]*3
        counter.data.set.surplus_power_left = 4000

    allocated = data.data.cp_data["cp4"]
    pv = data.data.cp_data["cp5"]
    for cp, target, required, used_phases in [(allocated, 16, 16, 3), (pv, 6, 32, phases)]:
        cp.data.control_parameter.chargemode = Chargemode.PV_CHARGING
        cp.data.control_parameter.submode = Chargemode.PV_CHARGING
        cp.data.control_parameter.state = ChargepointState.CHARGING_ALLOWED
        cp.data.control_parameter.min_current = 6
        cp.data.control_parameter.required_current = required
        cp.data.control_parameter.required_currents = [required]*used_phases + [0]*(3-used_phases)
        cp.data.control_parameter.timestamp_charge_start = 0
        cp.data.get.charge_state = True
        cp.data.get.currents = [target]*used_phases + [0]*(3-used_phases)
        cp.data.get.voltages = [230]*3
        cp.data.get.evse_current = None
        cp.data.set.target_current = target
        cp.data.set.current_prev = target
        cp.data.set.charging_ev_data.ev_template.data.nominal_difference = 0
        cp.chargemode_changed = False

    SurplusControlled().set_surplus_current([allocated, pv])

    assert allocated.data.set.current == 16
    assert pv.data.set.current == 11
    expected_surplus = 4000 - 5*phases*230 if consider_less_charging else 4000
    for counter in data.data.counter_data.values():
        assert counter.data.set.surplus_power_left == pytest.approx(expected_surplus)


@pytest.mark.parametrize("phases", [1, 2, 3])
def test_additional_current_preserves_target_across_counter_levels(phases):
    """The previous stage's allocation may differ from the configured minimum."""
    cp = data.data.cp_data["cp4"]
    cp.data.control_parameter.chargemode = Chargemode.INSTANT_CHARGING
    cp.data.control_parameter.submode = Chargemode.INSTANT_CHARGING
    cp.data.control_parameter.min_current = 6
    cp.data.control_parameter.required_current = 16
    cp.data.control_parameter.required_currents = [16]*phases + [0]*(3-phases)
    cp.data.get.charge_state = True
    cp.data.get.voltages = [230]*3
    cp.data.set.target_current = 10
    for counter in data.data.counter_data.values():
        counter.data.set.raw_currents_left = [100]*3
        counter.data.set.raw_power_left = 40000

    AdditionalCurrent().set_additional_current([cp])

    assert cp.data.set.current == 16
    for counter in data.data.counter_data.values():
        assert counter.data.set.raw_power_left == pytest.approx(40000 - 6*phases*230)
        assert counter.data.set.raw_currents_left == [94]*phases + [100]*(3-phases)
