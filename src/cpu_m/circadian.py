"""Circadian lighting curve: target brightness and colour temperature.

Given the local time, returns a brightness (0-100 %) and a colour temperature
(2200-6000 K) following the sun: warm and dim at night, cool and bright at
midday, warm again in the evening.

Phases, in local hours, relative to sunrise / sunset:

    night    before dawn_start and after 23:00   8 %,  2200 K
    dawn     sunrise-45 min .. sunrise+60 min   15 -> 70 %, 2200 -> 3500 K
    day      until sunset-60 min                70 -> 100 -> 90 %, 3500 -> 5000 -> 4500 K
    dusk     sunset-60 min .. sunset+30 min     90 -> 40 %, 4500 -> 3000 K
    evening  until 23:00                        40 -> 12 %, 3000 -> 2200 K
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from .solar import raw_sun_times, SUNRISE_CLAMP_H, SUNSET_CLAMP_H

CT_MIN_K = 2200
CT_MAX_K = 6000
EVENING_END_H = 23.0


@dataclass
class CircadianTarget:
    brightness: int  # 0-100
    ct: int  # Kelvin
    phase: str  # night | dawn | day | dusk | evening
    sunrise_h: float
    sunset_h: float
    solar_noon_h: float


def _lerp(a: float, b: float, t: float) -> float:
    t = max(0.0, min(1.0, t))
    return a + (b - a) * t


def get_circadian_target(lat: float, lon: float, now: Optional[datetime] = None) -> CircadianTarget:
    now = now or datetime.now()
    sunrise, sunset, noon = raw_sun_times(lat, lon, now.date())
    sunrise = max(SUNRISE_CLAMP_H[0], min(SUNRISE_CLAMP_H[1], sunrise))
    sunset = max(SUNSET_CLAMP_H[0], min(SUNSET_CLAMP_H[1], sunset))
    if sunset <= sunrise:
        sunset = sunrise + 10.0
    h = now.hour + now.minute / 60.0 + now.second / 3600.0

    dawn_start = sunrise - 0.75
    dawn_end = sunrise + 1.0
    dusk_start = sunset - 1.0
    dusk_end = sunset + 0.5

    if h < dawn_start or h >= EVENING_END_H:
        bri, ct, phase = 8, 2200, "night"
    elif h < dawn_end:
        t = (h - dawn_start) / (dawn_end - dawn_start)
        bri, ct, phase = _lerp(15, 70, t), _lerp(2200, 3500, t), "dawn"
    elif h < dusk_start:
        if h <= noon:
            t = (h - dawn_end) / max(0.1, noon - dawn_end)
            bri, ct = _lerp(70, 100, t), _lerp(3500, 5000, t)
        else:
            t = (h - noon) / max(0.1, dusk_start - noon)
            bri, ct = _lerp(100, 90, t), _lerp(5000, 4500, t)
        phase = "day"
    elif h < dusk_end:
        t = (h - dusk_start) / (dusk_end - dusk_start)
        bri, ct, phase = _lerp(90, 40, t), _lerp(4500, 3000, t), "dusk"
    else:
        t = (h - dusk_end) / max(0.1, EVENING_END_H - dusk_end)
        bri, ct, phase = _lerp(40, 12, t), _lerp(3000, 2200, t), "evening"

    return CircadianTarget(
        brightness=max(0, min(100, int(round(bri)))),
        ct=max(CT_MIN_K, min(CT_MAX_K, int(round(ct)))),
        phase=phase,
        sunrise_h=sunrise,
        sunset_h=sunset,
        solar_noon_h=noon,
    )


def format_hours(h: float) -> str:
    hh = int(h)
    mm = int(round((h - hh) * 60))
    if mm == 60:
        hh, mm = hh + 1, 0
    return f"{hh:02d}:{mm:02d}"
