"""Register catalogue for the energy / weather / irrigation Modbus map (excerpt).

The controller is a Modbus TCP *slave*. A Technische Alternative C.M.I. (the
master) writes measurements into holding registers and reads commands back.
This file documents each register once, so the poller, the web diagnostics and
the tests all share the same map.

Only a subset of the real map is published here (energy, weather, irrigation);
presence, security and lighting registers are intentionally left out.

kind       coil | hr (holding register)
direction  who writes it: "controller" (this software) or "cmi" (the gateway)
scale      multiply the raw integer by this to get the value in `unit`
signed     16-bit two's complement (pymodbus returns 0..65535)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple


@dataclass(frozen=True)
class Register:
    addr: int
    kind: str
    name: str
    domain: str
    direction: str
    unit: str = ""
    scale: float = 1.0
    signed: bool = False
    timeout_min: Optional[int] = None
    note: str = ""


def _hr(addr, name, domain, direction, unit="", scale=1.0, signed=False, timeout_min=None, note=""):
    return Register(addr, "hr", name, domain, direction, unit, scale, signed, timeout_min, note)


def _coil(addr, name, domain, direction, unit="on/off", timeout_min=None, note=""):
    return Register(addr, "coil", name, domain, direction, unit, 1.0, False, timeout_min, note)


REGISTERS: List[Register] = [
    # --- irrigation (controller writes, gateway reads) -------------------
    _coil(2000, "Irrigation vegetable garden", "irrigation", "controller", timeout_min=60,
          note="safety timeout 60 min"),
    _coil(2001, "Irrigation orchard", "irrigation", "controller", timeout_min=90,
          note="safety timeout 90 min"),
    _coil(2002, "Irrigation hedge", "irrigation", "controller", timeout_min=90,
          note="safety timeout 90 min"),

    # --- energy commands (read/write) ---------------------------------------
    _hr(2200, "Minimum SoC, occupied", "energy", "controller", "%", note="default 10"),
    _hr(2201, "Water-heater boost command", "energy", "controller", "0-3",
        note="0=Auto 1=grid boost 2=max 3=cancel"),
    _hr(2202, "Battery command", "energy", "controller", "0-2",
        note="0=Auto 1=block 2=force charge"),
    _hr(2206, "Target indoor humidity", "energy", "controller", "%", note="default 45"),
    _hr(2208, "Maximum battery charge power", "energy", "controller", "W",
        note="0 at night; capped by the horizon forecast"),
    _hr(2209, "Laundry enable", "energy", "controller", "0/1"),
    _hr(2210, "UV water treatment", "energy", "controller", "0/1", timeout_min=60,
        note="about 700 W, ON for 60 min in a learned slot"),

    # --- measurements written by the gateway ------------------------------------
    _hr(2300, "Outdoor temperature", "energy", "cmi", "degC", 0.1),
    _hr(2301, "Irradiance", "energy", "cmi", "W/m2",
        note="overcast threshold 450 W/m2"),
    _hr(2302, "Outdoor relative humidity", "energy", "cmi", "%", 0.1),
    _hr(2304, "Living-room temperature", "energy", "cmi", "degC", 0.1),
    _hr(2307, "Indoor relative humidity", "energy", "cmi", "%", 0.1),
    _hr(2309, "Tank temperature, top", "energy", "cmi", "degC", 0.1),
    _hr(2312, "Tank temperature, bottom", "energy", "cmi", "degC", 0.1),
    _hr(2313, "Water-heater power", "energy", "cmi", "W"),
    _hr(2314, "Water-heater boost state", "energy", "cmi", "0-2"),
    _hr(2316, "Grid power", "energy", "cmi", "W", signed=True, note="+ import / - export"),
    _hr(2317, "PV power, total", "energy", "cmi", "W"),
    _hr(2318, "Battery state of charge", "energy", "cmi", "%"),
    _hr(2319, "Battery discharge power", "energy", "cmi", "W", note="always positive"),
    _hr(2320, "Battery charge power", "energy", "cmi", "W", note="always positive"),
    _hr(2321, "PV power, array A", "energy", "cmi", "W"),
    _hr(2322, "PV power, array B", "energy", "cmi", "W"),
    _hr(2324, "Wind speed", "weather", "cmi", "km/h", note="used by the blinds protection"),
    _coil(3000, "Rain", "weather", "cmi", note="0=dry 1=rain"),
]

BY_ADDR: Dict[int, Register] = {r.addr: r for r in REGISTERS}

# Overcast threshold and UV run length, shared with the decision engine.
OVERCAST_WM2 = 450
UV_DURATION_MIN = 60


def to_int16(raw: int) -> int:
    """Interpret a 0..65535 register as a signed 16-bit integer."""
    v = int(raw) & 0xFFFF
    return v - 0x10000 if v >= 0x8000 else v


def decode(reg: Register, raw: int) -> float:
    """Raw register value -> engineering value (sign and scale applied)."""
    value = to_int16(raw) if reg.signed else int(raw)
    return value * reg.scale


def by_domain(domain: str) -> List[Register]:
    return [r for r in REGISTERS if r.domain == domain]


def contiguous_ranges(addrs: Iterable[int], max_gap: int = 1) -> List[Tuple[int, int]]:
    """Group addresses into (start, count) blocks.

    Reading a few contiguous blocks is more robust than reading isolated
    registers one by one; `max_gap` lets small holes be read through.
    """
    ordered = sorted(set(addrs))
    if not ordered:
        return []
    ranges: List[Tuple[int, int]] = []
    start = prev = ordered[0]
    for a in ordered[1:]:
        if a - prev > max_gap:
            ranges.append((start, prev - start + 1))
            start = a
        prev = a
    ranges.append((start, prev - start + 1))
    return ranges


def validate_catalog(registers: Iterable[Register] = REGISTERS) -> List[str]:
    """Return a list of problems (duplicate addresses, bad kinds); empty if clean."""
    problems: List[str] = []
    seen: Dict[Tuple[str, int], str] = {}
    for r in registers:
        if r.kind not in ("coil", "hr"):
            problems.append(f"{r.addr}: unknown kind {r.kind!r}")
        key = (r.kind, r.addr)
        if key in seen:
            problems.append(f"{r.addr}: duplicate of {seen[key]!r}")
        seen[key] = r.name
    return problems
