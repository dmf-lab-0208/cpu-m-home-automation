"""Blind position decision as a pure function.

Convention: 0 = fully open, 100 = fully closed. A target is a closed
percentage, and protection rules are expressed as *floors* on that value
(e.g. "at most 80 % open" is a floor of 20 % closed).

Priority, highest first:

    P1  wind / rain      night or nobody home -> closed; otherwise a floor
    P2  shower / bath    floor on the bathroom blinds, closed at night
    P9  nobody home      75 % closed by day, 100 % at night
        occupied, night  100 %
        occupied, before the morning reference time -> 100 %
    P7  occupied, day, facade in the sun -> shading percentage for that blind
        occupied, day, facade in the shade -> open

Manual overrides and randomised presence simulation are handled elsewhere;
this function only answers "what should an automatic blind do right now?".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

OPEN = 0
CLOSED = 100

MORNING_REFERENCE_H = 8.5  # blinds stay closed before this local hour


@dataclass
class Policy:
    wind_floor_pct: int = 20  # occupied + day + wind: at most 80 % open
    rain_floor_pct: int = 75  # occupied + day + rain: at most 25 % open
    away_floor_pct: int = 75  # nobody home: every blind at least this closed
    away_day_pct: int = 75
    shower_floors: Dict[str, int] = field(
        default_factory=lambda: {"bathroom_a": 80, "bathroom_b": 50}
    )
    default_shading_pct: int = 60


@dataclass
class Context:
    blind: str
    exposed: bool  # facade currently receives direct sun
    occupied: bool
    is_day: bool
    local_hour: float
    wind: bool = False
    rain: bool = False
    shower: bool = False
    shading_pct: Optional[int] = None  # per-blind override of the shading target


def _apply_floors(pct: int, reason: str, ctx: Context, policy: Policy) -> Tuple[int, str]:
    tags: List[str] = []

    if not ctx.occupied and pct < policy.away_floor_pct:
        pct = policy.away_floor_pct
        tags.append(f"away min {pct}%")

    if ctx.occupied and ctx.is_day:
        if ctx.wind and pct < policy.wind_floor_pct:
            pct = policy.wind_floor_pct
            tags.append(f"wind min {pct}%")
        if ctx.rain and pct < policy.rain_floor_pct:
            pct = policy.rain_floor_pct
            tags.append(f"rain min {pct}%")

    if ctx.shower and ctx.blind in policy.shower_floors:
        if not ctx.is_day:
            return CLOSED, f"P2 shower {ctx.blind} night -> 100%"
        floor = policy.shower_floors[ctx.blind]
        if pct < floor:
            pct = floor
            tags.append(f"shower {ctx.blind} min {floor}%")

    return (pct, f"{reason} + {' + '.join(tags)}") if tags else (pct, reason)


def blind_target(ctx: Context, policy: Optional[Policy] = None) -> Tuple[int, str]:
    """Return (closed_percentage, reason) for one automatic blind."""
    policy = policy or Policy()

    if (ctx.wind or ctx.rain) and (not ctx.is_day or not ctx.occupied):
        what = "+".join(n for n, on in (("wind", ctx.wind), ("rain", ctx.rain)) if on)
        mode = "night" if not ctx.is_day else "away"
        return CLOSED, f"P1 {what} {mode} -> 100%"

    if not ctx.occupied:
        if ctx.is_day:
            return _apply_floors(policy.away_day_pct, "P9 away day", ctx, policy)
        return _apply_floors(CLOSED, "P9 away night", ctx, policy)

    if not ctx.is_day:
        return _apply_floors(CLOSED, "P9bis occupied night -> 100%", ctx, policy)

    if ctx.local_hour < MORNING_REFERENCE_H:
        return _apply_floors(CLOSED, "morning reference -> 100%", ctx, policy)

    if ctx.exposed:
        pct = ctx.shading_pct if ctx.shading_pct is not None else policy.default_shading_pct
        return _apply_floors(pct, f"P7 shading {pct}%", ctx, policy)

    return _apply_floors(OPEN, "shade + occupied -> open", ctx, policy)
