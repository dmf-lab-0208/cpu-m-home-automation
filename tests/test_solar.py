from datetime import date, datetime

import pytest

from cpu_m.solar import (
    SolarPosition, angle_in_window, calculate_sun_times, day_of_year,
    get_solar_position, is_exposed,
)

LAT, LON = 45.0, 9.0  # example site


def test_day_of_year():
    assert day_of_year(date(2026, 1, 1)) == 1
    assert day_of_year(date(2026, 12, 31)) == 365
    assert day_of_year(date(2024, 3, 1)) == 61  # leap year


def test_summer_day_is_longer_than_winter_day():
    sr_s, ss_s = calculate_sun_times(LAT, LON, date(2026, 6, 21))
    sr_w, ss_w = calculate_sun_times(LAT, LON, date(2026, 12, 21))
    assert (ss_s - sr_s) > (ss_w - sr_w) + 3


def test_noon_sun_is_high_in_summer_and_south():
    pos = get_solar_position(LAT, LON, datetime(2026, 6, 21, 13, 40))
    assert pos.is_day
    assert pos.elevation > 60
    assert 160 <= pos.azimuth <= 200


def test_night_has_no_sun():
    pos = get_solar_position(LAT, LON, datetime(2026, 6, 21, 2, 0))
    assert not pos.is_day
    assert pos.elevation < 0


def test_morning_sun_is_east_evening_sun_is_west():
    am = get_solar_position(LAT, LON, datetime(2026, 6, 21, 8, 0))
    pm = get_solar_position(LAT, LON, datetime(2026, 6, 21, 19, 0))
    assert 60 < am.azimuth < 120
    assert 240 < pm.azimuth < 300


def test_angle_window_wraps_through_north():
    assert angle_in_window(350, 0, -80, 80)
    assert angle_in_window(10, 0, -80, 80)
    assert not angle_in_window(180, 0, -80, 80)


def test_facade_exposure():
    sun_in_south = SolarPosition(elevation=50, azimuth=180, sunrise_h=6, sunset_h=20, is_day=True)
    assert is_exposed("south", sun_in_south)
    assert is_exposed("South", sun_in_south)
    assert not is_exposed("north", sun_in_south)


def test_below_horizon_is_never_exposed():
    pos = SolarPosition(elevation=-5, azimuth=180, sunrise_h=6, sunset_h=20, is_day=False)
    assert not is_exposed("south", pos)


def test_unknown_orientation_is_not_exposed():
    pos = SolarPosition(elevation=40, azimuth=180, sunrise_h=6, sunset_h=20, is_day=True)
    assert not is_exposed("up", pos)


def test_custom_facades():
    pos = SolarPosition(elevation=40, azimuth=45, sunrise_h=6, sunset_h=20, is_day=True)
    assert is_exposed("front", pos, facades={"front": 40.0})
    assert not is_exposed("front", pos, facades={"front": 220.0})
