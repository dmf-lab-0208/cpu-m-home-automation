"""Sun position and facade exposure.

A compact solar model (declination + hour angle) that is accurate to about a
degree, which is plenty to decide whether a facade is in the sun. It has no
dependencies and is used by the blinds logic and the circadian lighting curve.

Azimuth convention: 0 = North, 90 = East, 180 = South, 270 = West.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime
from typing import Dict, Optional, Tuple

# Example facade orientations (compass degrees of the outward normal).
# Real values come from the config file; see config.example.yaml.
DEFAULT_FACADES: Dict[str, float] = {
    "east": 90.0,
    "south": 180.0,
    "west": 270.0,
    "north": 0.0,
}

# A facade is "exposed" while the sun azimuth is within
# [facade + WINDOW_START, facade + WINDOW_END] and above the horizon.
WINDOW_START_DEG = -80.0
WINDOW_END_DEG = 80.0

# Sanity clamps for sunrise / sunset in local hours (tuned for southern Italy).
SUNRISE_CLAMP_H = (4.5, 8.0)
SUNSET_CLAMP_H = (16.0, 21.5)


@dataclass
class SolarPosition:
    elevation: float
    azimuth: float
    sunrise_h: float
    sunset_h: float
    is_day: bool


def day_of_year(d: date) -> int:
    n1 = math.floor(275 * d.month / 9)
    n2 = math.floor((d.month + 9) / 12)
    n3 = 1 + math.floor((d.year - 4 * math.floor(d.year / 4) + 2) / 3)
    return int(n1 - (n2 * n3) + d.day - 30)


def tz_offset(month: int) -> float:
    """Approximate Central European offset: CEST (UTC+2) April-October, else CET."""
    return 2.0 if 4 <= month <= 10 else 1.0


def declination_deg(d: date) -> float:
    return 23.45 * math.sin(math.radians(360.0 * (284 + day_of_year(d)) / 365.0))


def raw_sun_times(lat: float, lon: float, d: date) -> Tuple[float, float, float]:
    """Return (sunrise, sunset, solar_noon) in local hours, without clamping."""
    decl_rad = math.radians(declination_deg(d))
    lat_rad = math.radians(lat)
    cos_ha = max(-1.0, min(1.0, -math.tan(lat_rad) * math.tan(decl_rad)))
    ha = math.degrees(math.acos(cos_ha))
    shift = -lon / 15.0 + tz_offset(d.month)
    return 12.0 - ha / 15.0 + shift, 12.0 + ha / 15.0 + shift, 12.0 + shift


def calculate_sun_times(lat: float, lon: float, when: Optional[date] = None) -> Tuple[float, float]:
    """Return (sunrise_h, sunset_h) in local hours, clamped to sane bounds."""
    d = when or date.today()
    sunrise, sunset, _ = raw_sun_times(lat, lon, d)
    sunrise = max(SUNRISE_CLAMP_H[0], min(SUNRISE_CLAMP_H[1], sunrise))
    sunset = max(SUNSET_CLAMP_H[0], min(SUNSET_CLAMP_H[1], sunset))
    if sunset <= sunrise:
        sunset = sunrise + 10.0
    return sunrise, sunset


def get_solar_position(lat: float, lon: float, now: Optional[datetime] = None) -> SolarPosition:
    now = now or datetime.now()
    d = now.date()
    sunrise, sunset = calculate_sun_times(lat, lon, d)

    decl_rad = math.radians(declination_deg(d))
    lat_rad = math.radians(lat)
    local_h = now.hour + now.minute / 60.0 + now.second / 3600.0
    solar_time = local_h - tz_offset(d.month) + lon / 15.0
    ha_rad = math.radians(15.0 * (solar_time - 12.0))

    sin_el = (
        math.sin(lat_rad) * math.sin(decl_rad)
        + math.cos(lat_rad) * math.cos(decl_rad) * math.cos(ha_rad)
    )
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, sin_el))))
    cos_el = math.cos(math.radians(elevation)) + 1e-12

    sin_az = (-math.cos(decl_rad) * math.sin(ha_rad)) / cos_el
    cos_az = (
        math.sin(decl_rad) * math.cos(lat_rad)
        - math.cos(decl_rad) * math.sin(lat_rad) * math.cos(ha_rad)
    ) / cos_el
    azimuth = math.degrees(math.atan2(sin_az, cos_az)) % 360.0

    return SolarPosition(
        elevation=round(elevation, 2),
        azimuth=round(azimuth, 2),
        sunrise_h=round(sunrise, 3),
        sunset_h=round(sunset, 3),
        is_day=(sunrise <= local_h <= sunset) and elevation > 0,
    )


def angle_in_window(az: float, center: float, d_start: float, d_end: float) -> bool:
    """True if az lies in [center + d_start, center + d_end] (modulo 360)."""
    start = (center + d_start) % 360.0
    end = (center + d_end) % 360.0
    az = az % 360.0
    if start <= end:
        return start <= az <= end
    return az >= start or az <= end  # window wraps through 0 degrees


def is_exposed(
    orientation: str,
    pos: SolarPosition,
    facades: Optional[Dict[str, float]] = None,
) -> bool:
    """True if the facade facing `orientation` currently receives direct sun."""
    if not 0.0 < pos.elevation <= 90.0:
        return False
    center = (facades or DEFAULT_FACADES).get(orientation.strip().lower())
    if center is None:
        return False
    return angle_in_window(pos.azimuth, center, WINDOW_START_DEG, WINDOW_END_DEG)
