from datetime import datetime

from cpu_m.decision_engine import DecisionEngine

NOW = datetime(2026, 6, 21, 15, 0)
E = DecisionEngine()


def kinds(plan):
    return [(a.target, a.kind, a.value) for a in plan.actions]


def analysis(**kw):
    base = dict(soc=60, pv=4000, irr=700, hour=15, confidence=0.8, grid=-300)
    base.update(kw)
    return base


def test_flex_blocked_on_low_soc_and_low_pv():
    p = E.plan(analysis(soc=10, pv=100), occupied=True,
               ctx={"laundry_in_window": True}, now=NOW)
    assert p.blocked
    assert ("hr2209", "laundry", 1) not in kinds(p)


def test_flex_not_blocked_with_good_pv():
    p = E.plan(analysis(soc=10, pv=2000), occupied=True,
               ctx={"laundry_in_window": True}, now=NOW)
    assert not p.blocked
    assert ("hr2209", "laundry", 1) in kinds(p)


def test_uv_starts_in_slot_when_occupied():
    p = E.plan(analysis(), occupied=True, ctx={"uv_slot_ok": True, "uv_slot_label": "15:00"}, now=NOW)
    assert ("hr2210", "uv_on", 1) in kinds(p)


def test_uv_not_in_midday_quiet_window_when_occupied():
    p = E.plan(analysis(hour=12), occupied=True, ctx={"uv_slot_ok": True}, now=NOW)
    assert ("hr2210", "uv_on", 1) not in kinds(p)


def test_uv_only_once_per_day():
    p = E.plan(analysis(), occupied=True, ctx={"uv_slot_ok": True, "uv_done_today": True}, now=NOW)
    assert all(a.kind != "uv_on" for a in p.actions)


def test_uv_away_needs_explicit_ok():
    ctx = {"uv_slot_ok": True}
    assert all(a.kind != "uv_on" for a in E.plan(analysis(), occupied=False, ctx=ctx, now=NOW).actions)
    ctx["uv_absent_ok"] = True
    assert any(a.kind == "uv_on" for a in E.plan(analysis(), occupied=False, ctx=ctx, now=NOW).actions)


def test_low_confidence_blocks_aggressive_actions():
    p = E.plan(analysis(confidence=0.3, irr=100), occupied=True,
               ctx={"uv_slot_ok": True, "heater_boost": 2}, now=NOW)
    assert all(a.kind not in ("uv_on", "heater_boost", "irrigation_shift") for a in p.actions)


def test_heater_auto_when_tank_hot_boost_when_cold_never_away():
    hot = E.plan(analysis(), occupied=True, ctx={"tank_c": 50}, now=NOW)
    assert ("hr2201", "heater_auto", 0) in kinds(hot)
    cold = E.plan(analysis(), occupied=True, ctx={"tank_c": 30, "heater_boost": 1}, now=NOW)
    assert ("hr2201", "heater_boost", 1) in kinds(cold)
    away = E.plan(analysis(), occupied=False, ctx={"tank_c": 30, "heater_boost": 1}, now=NOW)
    assert all(a.target != "hr2201" for a in away.actions)


def test_overcast_sky_suggests_irrigation_shift():
    p = E.plan(analysis(irr=300), occupied=True, now=NOW)
    assert ("irrigation", "irrigation_shift", 1) in kinds(p)
    p = E.plan(analysis(irr=800), occupied=True, now=NOW)
    assert all(a.kind != "irrigation_shift" for a in p.actions)


def test_actions_sorted_by_priority():
    p = E.plan(analysis(irr=300), occupied=True,
               ctx={"uv_slot_ok": True, "tank_c": 50, "laundry_in_window": True}, now=NOW)
    prios = [a.priority for a in p.actions]
    assert prios == sorted(prios)


def test_plan_to_dict_roundtrip():
    d = E.plan(analysis(), occupied=True, now=NOW).to_dict()
    assert set(d) >= {"ts", "actions", "notes", "blocked", "confidence", "summary"}


# ----------------------------------------------------------------------- AC
ZONES_ON = {z: {"switch": "off", "setpoint_c": 24} for z in ("living", "master", "family")}


def test_ac_turns_on_when_hot_with_pv():
    p = E.plan_ac({"pv": 3000, "irr": 700, "t_ext": 31, "confidence": 0.8},
                  zones=ZONES_ON, occupied=True, now=NOW)
    assert [(a.target, a.kind) for a in p.actions] == [("living", "on")]


def test_ac_manual_zone_is_skipped():
    p = E.plan_ac({"pv": 3000, "irr": 700, "t_ext": 31, "confidence": 0.8},
                  zones=ZONES_ON, phases={"living": "manual"}, occupied=True, now=NOW)
    assert [(a.target, a.kind) for a in p.actions] == [("master", "on")]


def test_ac_away_without_sun_switches_one_zone_off():
    zones = {z: {"switch": "on"} for z in ("living", "master", "family")}
    p = E.plan_ac({"pv": 0, "irr": 0, "confidence": 0.8}, zones=zones, occupied=False, now=NOW)
    assert [(a.target, a.kind) for a in p.actions] == [("family", "off")]


def test_ac_temperature_in_tenths_is_rescaled():
    p = E.plan_ac({"pv": 3000, "irr": 700, "t_ext": 310, "confidence": 0.8},
                  zones=ZONES_ON, occupied=True, now=NOW)
    assert p.actions and p.actions[0].kind == "on"


def test_ac_setpoint_moves_one_degree_toward_reference():
    zones = {"living": {"switch": "on", "setpoint_c": 22}}
    p = E.plan_ac({"pv": 100, "irr": 100, "t_ext": 25, "confidence": 0.8},
                  zones=zones, refs={"living": 25}, occupied=True, now=NOW)
    assert (p.actions[0].kind, p.actions[0].value) == ("setpoint", 23.0)


def test_ac_blocked_on_low_soc_and_pv():
    p = E.plan_ac({"pv": 100, "irr": 500, "t_ext": 33, "soc": 10, "confidence": 0.9},
                  zones=ZONES_ON, occupied=True, now=NOW)
    assert not p.actions
