"""Six-hour energy horizon: PV, load, battery state of charge.

Hour-by-hour balance used to decide how much flexible load the house can
absorb without importing from the grid or exporting:

    PV[0]    = measured inverter power (when available)
    PV[h>0]  = forecast GHI (W/m2) x irr_to_pv factor
    LOAD     = baseload + comfort (AC, floor heating, towel rail) + flexible loads
    residual = PV - LOAD
               > +export floor -> charge battery first, then divert to the water heater
               < -export floor -> discharge battery (never below the SoC floor)
    SoC[h+1] = SoC[h] + net_battery / capacity x 100

All sizes (battery capacity, export floor, SoC floors) are parameters; the
defaults below are example values.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence

CAPACITY_WH = 10200.0
EXPORT_FLOOR_W = 70.0
SOC_MIN_OCCUPIED = 10.0
SOC_MIN_AWAY = 20.0
SOC_MAX = 100.0
MAX_DISCHARGE_W = 4000.0
HORIZON_HOURS = 6


@dataclass
class HourStep:
    h_offset: int
    hour_local: int
    ghi_wm2: float
    pv_w: float
    baseload_w: float
    comfort_w: float
    flex_w: float
    load_w: float
    heater_w: float  # surplus diverted to the water heater
    net_batt_w: float  # > 0 charging, < 0 discharging
    soc_pct: float
    note: str = ""


@dataclass
class HorizonResult:
    ts: str
    soc0: float
    soc_plus_6h: float
    soc_evening: Optional[float]
    evening_hour: float
    steps: List[HourStep] = field(default_factory=list)
    pv_energy_wh: float = 0.0
    load_energy_wh: float = 0.0
    flex_energy_wh: float = 0.0
    irr_to_pv: float = 5.85
    notes: List[str] = field(default_factory=list)
    uv_slot_hour: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _clamp_soc(x: float) -> float:
    return max(0.0, min(SOC_MAX, float(x)))


def _baseload_at(hourly: Optional[Sequence[float]], hour: int, default: float) -> float:
    if hourly and len(hourly) == 24:
        return float(hourly[int(hour) % 24])
    return float(default)


def _synth_ghi_from_pv(pv0_w: float, factor: float, hour_now: float) -> List[float]:
    """Rough bell-shaped GHI profile (peak 13:00) scaled to the live PV power."""
    g0 = pv0_w / max(1.0, factor)
    rel = []
    for i in range(HORIZON_HOURS):
        h = (int(hour_now) + i) % 24
        if h < 6 or h >= 20:
            rel.append(0.0)
        else:
            x = abs(h - 13) / 7.0
            rel.append(max(0.05, 1.0 - x * x))
    r0 = rel[0] if rel[0] > 0.05 else 0.5
    return [g0 * (r / r0) for r in rel]


def build_horizon(
    *,
    soc0: float,
    hour_now: Optional[float] = None,
    month: Optional[int] = None,
    ghi_series: Optional[Sequence[float]] = None,
    pv0_w: Optional[float] = None,
    irr_to_pv: float = 5.85,
    baseload_hourly: Optional[Sequence[float]] = None,
    baseload_default_w: float = 400.0,
    load0_w: Optional[float] = None,
    ac_w_now: float = 0.0,
    floor_heating_w: float = 0.0,
    towel_rail_w: float = 0.0,
    uv_wh_remaining: float = 0.0,
    uv_power_w: float = 700.0,
    uv_preferred_hours: Optional[Sequence[int]] = None,
    laundry_wh: float = 0.0,
    laundry_power_w: float = 500.0,
    laundry_in_window: bool = False,
    irrigation_wh: float = 0.0,
    irrigation_power_w: float = 600.0,
    irrigation_hours: Optional[Sequence[int]] = None,
    charge_cap_w: float = 3500.0,
    occupied: Optional[bool] = True,
    source_ghi: str = "none",
    source_pv0: str = "none",
    season: str = "summer",
    now: Optional[datetime] = None,
) -> HorizonResult:
    now = now or datetime.now()
    if hour_now is None:
        hour_now = now.hour + now.minute / 60.0
    month = month if month is not None else now.month
    end_h = 19.0 if 4 <= month <= 9 else 17.5  # end of useful solar day
    factor = max(1.0, float(irr_to_pv or 5.85))

    series = [max(0.0, float(x or 0)) for x in list(ghi_series or [])]
    series += [0.0] * (HORIZON_HOURS - len(series))
    series = series[:HORIZON_HOURS]

    notes: List[str] = []
    # No GHI forecast but the panels are producing: synthesise a profile so the
    # trajectory is not a flat zero (which would collapse the projected SoC).
    if sum(series) < 5.0 and pv0_w is not None and float(pv0_w) > 100 and 6 <= int(hour_now) < 20:
        series = _synth_ghi_from_pv(float(pv0_w), factor, hour_now)
        source_ghi = (source_ghi or "none") + "+synth_pv0"
        notes.append(f"GHI synthesised from PV0={pv0_w:.0f}W")

    preferred_uv = set(uv_preferred_hours or {8, 9, 10, 14, 15, 16, 17})
    irrigation_slots = set(irrigation_hours or [])

    uv_left = max(0.0, float(uv_wh_remaining or 0))
    laundry_left = max(0.0, float(laundry_wh or 0)) if laundry_in_window else 0.0
    irrigation_left = max(0.0, float(irrigation_wh or 0))
    ac = max(0.0, float(ac_w_now or 0))
    floor_heating = max(0.0, float(floor_heating_w or 0))
    towel_rail = max(0.0, float(towel_rail_w or 0))

    soc = _clamp_soc(soc0)
    steps: List[HourStep] = []
    pv_wh = load_wh = flex_wh = 0.0
    evening_soc: Optional[float] = None
    uv_slot: Optional[int] = None

    for i in range(HORIZON_HOURS):
        h_abs = hour_now + i
        h_loc = int(h_abs) % 24
        ghi = 0.0 if (h_loc >= 20 or h_loc < 6) else series[i]
        pv = max(0.0, float(pv0_w)) if (i == 0 and pv0_w is not None) else ghi * factor

        # Hour 0 with a live total-load reading: that already includes AC, so only
        # flexible loads are added on top. Later hours use the learned baseload
        # plus an estimate of comfort loads (never "live load x 6 h").
        if i == 0 and load0_w is not None and load0_w > 50:
            base, comfort = float(load0_w), 0.0
        else:
            base = _baseload_at(baseload_hourly, h_loc, baseload_default_w)
            ac_h = ac * (0.35 if (h_loc >= 22 or h_loc < 7) else 1.0)
            heating_h = floor_heating if season == "winter" else 0.0
            comfort = ac_h + heating_h + towel_rail

        flex = 0.0
        bits: List[str] = []
        if uv_left > 50 and h_loc in preferred_uv and 7 <= h_loc < 20:
            take = min(uv_left, float(uv_power_w))
            flex, uv_left = flex + take, uv_left - take
            bits.append(f"UV~{take:.0f}")
            uv_slot = h_loc if uv_slot is None else uv_slot
        if laundry_left > 50:
            take = min(laundry_left, float(laundry_power_w))
            flex, laundry_left = flex + take, laundry_left - take
            bits.append(f"laundry~{take:.0f}")
        if irrigation_left > 50 and (not irrigation_slots or h_loc in irrigation_slots):
            take = min(irrigation_left, float(irrigation_power_w))
            flex, irrigation_left = flex + take, irrigation_left - take
            bits.append(f"irrigation~{take:.0f}")

        load = base + comfort + flex
        residual = pv - load
        headroom = 0.0 if soc >= 98.0 else float(charge_cap_w)

        heater = 0.0
        if residual > EXPORT_FLOOR_W:
            net_batt = min(residual, headroom)
            heater = max(0.0, residual - net_batt)
            if heater < EXPORT_FLOOR_W:
                heater = 0.0
        elif residual < -EXPORT_FLOOR_W:
            floor = SOC_MIN_OCCUPIED if occupied is not False else SOC_MIN_AWAY
            net_batt = -min(-residual, MAX_DISCHARGE_W) if soc > floor + 1 else 0.0
        else:
            net_batt = 0.0

        soc = _clamp_soc(soc + net_batt / CAPACITY_WH * 100.0)
        pv_wh += pv
        load_wh += load
        flex_wh += flex
        steps.append(HourStep(
            h_offset=i, hour_local=h_loc, ghi_wm2=round(ghi, 1), pv_w=round(pv),
            baseload_w=round(base), comfort_w=round(comfort), flex_w=round(flex),
            load_w=round(load), heater_w=round(heater), net_batt_w=round(net_batt),
            soc_pct=round(soc, 2), note="+".join(bits),
        ))
        if h_abs < end_h or evening_soc is None:
            evening_soc = soc

    if hour_now >= end_h:
        evening_soc = float(soc0)
        notes.append("solar day over: SoC+6h is the night horizon")
    notes.append(
        f"GHI={source_ghi} PV0={source_pv0} factor={factor:.2f} "
        f"PV_6h={pv_wh:.0f}Wh load={load_wh:.0f}Wh flex={flex_wh:.0f}Wh"
    )

    return HorizonResult(
        ts=now.isoformat(timespec="seconds"), soc0=float(soc0),
        soc_plus_6h=float(steps[-1].soc_pct if steps else soc0),
        soc_evening=evening_soc, evening_hour=end_h, steps=steps,
        pv_energy_wh=round(pv_wh), load_energy_wh=round(load_wh),
        flex_energy_wh=round(flex_wh), irr_to_pv=factor, notes=notes, uv_slot_hour=uv_slot,
    )
