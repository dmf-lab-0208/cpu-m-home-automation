from datetime import datetime

from cpu_m.horizon_forecast import CAPACITY_WH, build_horizon

NOON = datetime(2026, 6, 21, 12, 0)


def run(**kw):
    base = dict(soc0=50, hour_now=12.0, month=6, now=NOON, ghi_series=[800] * 6)
    base.update(kw)
    return build_horizon(**base)


def test_sunny_surplus_charges_battery():
    r = run(baseload_default_w=400)
    assert len(r.steps) == 6
    assert r.steps[0].net_batt_w > 0
    assert r.soc_plus_6h > 50


def test_soc_is_clamped_to_100():
    r = run(soc0=99, ghi_series=[1000] * 6)
    assert all(s.soc_pct <= 100 for s in r.steps)


def test_night_discharges_the_battery():
    r = run(soc0=50, ghi_series=[0] * 6, hour_now=21.0, now=datetime(2026, 6, 21, 21, 0),
            baseload_default_w=500)
    socs = [s.soc_pct for s in r.steps]
    assert socs == sorted(socs, reverse=True)
    assert r.soc_plus_6h < 50


def test_no_discharge_at_or_below_the_soc_floor():
    # floor is 10 % while occupied; the model stops discharging at floor + 1
    r = run(soc0=11, ghi_series=[0] * 6, hour_now=21.0, now=datetime(2026, 6, 21, 21, 0),
            baseload_default_w=1500)
    assert r.soc_plus_6h == 11
    # away: the floor is higher (20 %), so 15 % is already protected
    r = run(soc0=15, ghi_series=[0] * 6, hour_now=21.0, now=datetime(2026, 6, 21, 21, 0),
            baseload_default_w=1500, occupied=False)
    assert r.soc_plus_6h == 15


def test_night_hours_have_zero_ghi_and_zero_pv():
    r = run(hour_now=22.0, now=datetime(2026, 6, 21, 22, 0), ghi_series=[500] * 6)
    assert all(s.ghi_wm2 == 0 and s.pv_w == 0 for s in r.steps)


def test_surplus_beyond_battery_goes_to_heater():
    r = run(soc0=100, ghi_series=[900] * 6, baseload_default_w=300)
    assert r.steps[0].heater_w > 0


def test_small_surplus_below_export_floor_is_not_diverted():
    r = run(soc0=100, ghi_series=[0] * 6, pv0_w=380, load0_w=400)
    assert r.steps[0].heater_w == 0


def test_uv_is_scheduled_in_preferred_hour():
    r = run(uv_wh_remaining=700, uv_preferred_hours=[14])
    assert r.uv_slot_hour == 14
    assert r.flex_energy_wh == 700


def test_flex_load_reduces_soc_gain():
    base = run()
    flex = run(uv_wh_remaining=700, uv_preferred_hours=[12, 13, 14])
    assert flex.load_energy_wh > base.load_energy_wh


def test_synthetic_ghi_when_forecast_missing_but_pv_live():
    r = run(ghi_series=[], pv0_w=3000)
    assert any("synthesised" in n for n in r.notes)
    assert r.steps[0].pv_w == 3000


def test_battery_capacity_math():
    r = run(soc0=0, ghi_series=[1000] * 6, baseload_default_w=0, charge_cap_w=1020)
    # one hour at 1020 W on a 10.2 kWh battery = +10 %
    assert round(r.steps[0].soc_pct, 1) == round(1020 / CAPACITY_WH * 100, 1)


def test_evening_soc_after_solar_day_equals_soc0():
    r = run(hour_now=20.0, now=datetime(2026, 6, 21, 20, 0), soc0=64, ghi_series=[0] * 6)
    assert r.soc_evening == 64
