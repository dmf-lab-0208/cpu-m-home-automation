from cpu_m.blinds import CLOSED, OPEN, Context, Policy, blind_target


def ctx(**kw):
    base = dict(blind="living", exposed=False, occupied=True, is_day=True, local_hour=14.0)
    base.update(kw)
    return Context(**base)


def test_occupied_day_in_shade_is_open():
    assert blind_target(ctx())[0] == OPEN


def test_occupied_day_in_sun_uses_shading_pct():
    assert blind_target(ctx(exposed=True, shading_pct=70))[0] == 70
    assert blind_target(ctx(exposed=True))[0] == Policy().default_shading_pct


def test_occupied_night_is_closed():
    assert blind_target(ctx(is_day=False))[0] == CLOSED


def test_blinds_stay_closed_before_morning_reference():
    assert blind_target(ctx(local_hour=7.0))[0] == CLOSED


def test_away_day_75_night_100():
    assert blind_target(ctx(occupied=False))[0] == 75
    assert blind_target(ctx(occupied=False, is_day=False))[0] == CLOSED


def test_wind_at_night_or_away_closes_everything():
    assert blind_target(ctx(wind=True, is_day=False))[0] == CLOSED
    assert blind_target(ctx(rain=True, occupied=False))[0] == CLOSED


def test_wind_by_day_when_occupied_sets_a_floor():
    pct, reason = blind_target(ctx(wind=True))
    assert pct == 20 and "wind" in reason


def test_rain_floor_is_stronger_than_wind_floor():
    pct, _ = blind_target(ctx(wind=True, rain=True))
    assert pct == 75


def test_shower_floor_applies_only_to_bathroom_blinds():
    assert blind_target(ctx(shower=True))[0] == OPEN
    assert blind_target(ctx(blind="bathroom_a", shower=True))[0] == 80
    assert blind_target(ctx(blind="bathroom_b", shower=True))[0] == 50


def test_shower_at_night_closes_bathroom_blind():
    assert blind_target(ctx(blind="bathroom_a", shower=True, is_day=False))[0] == CLOSED


def test_floor_never_lowers_a_higher_target():
    pct, _ = blind_target(ctx(blind="bathroom_b", shower=True, exposed=True, shading_pct=90))
    assert pct == 90
