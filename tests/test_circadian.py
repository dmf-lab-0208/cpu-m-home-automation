from datetime import datetime

from cpu_m.circadian import format_hours, get_circadian_target

LAT, LON = 45.0, 9.0
DAY = (2026, 6, 21)


def at(h, m=0):
    return get_circadian_target(LAT, LON, datetime(*DAY, h, m))


def test_deep_night_is_dim_and_warm():
    t = at(2)
    assert (t.phase, t.brightness, t.ct) == ("night", 8, 2200)


def test_midday_is_bright_and_cool():
    t = at(13, 40)
    assert t.phase == "day"
    assert t.brightness >= 95
    assert t.ct >= 4800


def test_evening_ramps_down_to_warm():
    early = at(21)
    late = at(22, 45)
    assert late.brightness < early.brightness
    assert late.ct <= early.ct
    assert late.ct >= 2200


def test_values_always_within_bounds():
    for h in range(24):
        for m in (0, 30):
            t = at(h, m)
            assert 0 <= t.brightness <= 100
            assert 2200 <= t.ct <= 6000


def test_dawn_brightness_increases():
    t0 = at(5, 0)
    t1 = at(6, 0)
    assert t1.brightness >= t0.brightness


def test_format_hours():
    assert format_hours(6.5) == "06:30"
    assert format_hours(7.999) == "08:00"
