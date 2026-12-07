"""Energy decision engine: turns a measurement snapshot into an action plan.

Input is a plain dict (state of charge, PV power, irradiance, grid power,
confidence, occupancy ...). Output is a `Plan`: a priority-sorted list of
`Action`s plus human-readable notes, so every decision can be explained in the
logs. The engine never writes to hardware; an executor applies the plan.

Rules:
  * Flexible loads are blocked when SoC < flex_soc_min and PV < flex_pv_min.
  * Confidence below `min_confidence` limits aggressive actions.
  * UV water treatment: only in a learned time slot, once a day, and outside
    the midday quiet window when someone is home.
  * Water-heater boost only when someone is home; Auto once the tank is hot.
  * Laundry follows a computed window and is blocked with the flexible loads.
  * Irrigation can shift to another time slot when the sky is overcast.
  * AC: switched on when hot and PV is available, off when nobody is home and
    there is no sun, one strong action per cycle, manual zones are skipped.

`target` strings (e.g. "hr2210") name the Modbus holding register an executor
would write; see modbus_catalog.py.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

OVERCAST_WM2 = 450.0
SURPLUS_EXPORT_FLOOR_W = 70.0
UV_QUIET_START_H = 11.0
UV_QUIET_END_H = 13.5
AC_ZONES_ON = ("living", "master", "family")
AC_ZONES_OFF_WHEN_AWAY = ("family", "master", "living")


@dataclass
class Action:
    domain: str
    target: str
    kind: str
    value: Any
    priority: int  # lower runs first
    reason: str
    confidence: float = 0.5

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Plan:
    ts: str = ""
    actions: List[Action] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    blocked: List[str] = field(default_factory=list)
    confidence: float = 0.5
    summary: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ts": self.ts,
            "actions": [a.to_dict() for a in self.actions],
            "notes": self.notes,
            "blocked": self.blocked,
            "confidence": self.confidence,
            "summary": self.summary,
        }


def _num(x: Any) -> Optional[float]:
    try:
        return float(x) if x is not None else None
    except (TypeError, ValueError):
        return None


class DecisionEngine:
    def __init__(self, cfg: Optional[Dict[str, Any]] = None):
        cfg = cfg or {}
        self.min_conf = float(cfg.get("min_confidence_aggressive", 0.55))
        self.flex_soc_min = float(cfg.get("flex_soc_min_pct", 20.0))
        self.flex_pv_min = float(cfg.get("flex_pv_min_w", 300.0))
        self.tank_target_c = float(cfg.get("tank_target_c", 45.0))
        self.overcast_wm2 = float(cfg.get("overcast_wm2", OVERCAST_WM2))

    # ------------------------------------------------------------------ energy
    def plan(
        self,
        analysis: Dict[str, Any],
        *,
        occupied: Optional[bool] = None,
        ctx: Optional[Dict[str, Any]] = None,
        now: Optional[datetime] = None,
    ) -> Plan:
        """Plan the energy actions.

        ctx (all optional): uv_done_today, uv_slot_ok, uv_slot_label, uv_absent_ok,
        tank_c, tank_target_c, heater_boost (0/1/2), laundry_in_window, laundry_now.
        """
        a = analysis
        ctx = ctx or {}
        now = now or datetime.now()
        plan = Plan(ts=now.isoformat(timespec="seconds"))

        soc, pv, irr = _num(a.get("soc")), _num(a.get("pv")), _num(a.get("irr"))
        hour = a.get("hour")
        hour = now.hour if hour is None else int(hour)
        conf = float(a.get("confidence") or 0.5)
        if occupied is None:
            occupied = a.get("occupied")
        plan.confidence = conf
        plan.summary = {"soc": soc, "pv": pv, "irr": irr, "hour": hour, "occupied": occupied}
        plan.notes.extend(str(n) for n in a.get("notes") or [])

        # 1) flexible loads blocked on a low battery and little sun
        flex_blocked = soc is not None and soc < self.flex_soc_min and (pv or 0) < self.flex_pv_min
        if flex_blocked:
            reason = (
                f"SoC {soc:.0f}% < {self.flex_soc_min:.0f}% "
                f"and PV {pv or 0:.0f}W < {self.flex_pv_min:.0f}W"
            )
            plan.blocked.append(reason)
            plan.notes.append(f"flexible loads blocked: {reason}")

        aggressive = conf >= self.min_conf
        if not aggressive:
            plan.notes.append(
                f"confidence {conf:.2f} < {self.min_conf:.2f}: aggressive actions limited"
            )

        # 2) surplus bookkeeping (grid < 0 means export)
        grid = _num(a.get("grid"))
        export_w = max(0.0, -grid) if grid is not None and grid < 0 else (0.0 if grid is not None else None)
        heater_w = _num(ctx.get("heater_w"))
        if export_w is not None and export_w <= SURPLUS_EXPORT_FLOOR_W:
            plan.notes.append("export <= floor: heater regulation is already near 0 W")
        elif heater_w is not None and heater_w > 500:
            plan.notes.append(f"heater absorbing {heater_w:.0f}W of surplus: other loads can take over")

        self._plan_uv(plan, ctx, occupied, aggressive, hour, conf)
        self._plan_heater(plan, ctx, occupied, aggressive, conf)
        self._plan_laundry(plan, a, ctx, flex_blocked, conf)

        # 3) irrigation shift on overcast sky
        overcast = irr is not None and irr <= self.overcast_wm2
        if overcast and aggressive:
            plan.actions.append(Action(
                "energy", "irrigation", "irrigation_shift", 1, 50,
                "overcast_shift_candidate", conf))
            plan.notes.append(f"irrigation: shift candidate (sky <= {self.overcast_wm2:.0f} W/m2)")
        elif not overcast:
            plan.notes.append("irrigation: no shift (clear sky)")

        plan.actions.sort(key=lambda x: x.priority)
        return plan

    def _plan_uv(self, plan, ctx, occupied, aggressive, hour, conf):
        label = str(ctx.get("uv_slot_label") or "")
        if ctx.get("uv_done_today"):
            plan.notes.append("UV already done today")
            return
        if not (aggressive and ctx.get("uv_slot_ok")):
            plan.notes.append(f"UV waiting for a better slot ({label or 'no slot'})")
            return
        outside_quiet = not (UV_QUIET_START_H <= hour < UV_QUIET_END_H)
        if occupied is True and outside_quiet:
            plan.actions.append(Action("energy", "hr2210", "uv_on", 1, 40, "uv_slot", conf))
            plan.notes.append(f"UV start, occupied ({label})")
        elif occupied is False and ctx.get("uv_absent_ok"):
            plan.actions.append(Action("energy", "hr2210", "uv_on", 1, 45, "uv_slot_away", conf))
            plan.notes.append(f"UV start, away ({label})")
        elif occupied is None:
            plan.notes.append("UV skipped: occupancy unknown")
        else:
            plan.notes.append("UV outside the allowed window despite a good slot")

    def _plan_heater(self, plan, ctx, occupied, aggressive, conf):
        if occupied is None:
            plan.notes.append("heater skipped: occupancy unknown")
            return
        if occupied is False:
            plan.notes.append("heater: no boost while away")
            return
        tank = _num(ctx.get("tank_c"))
        target = _num(ctx.get("tank_target_c")) or self.tank_target_c
        boost = _num(ctx.get("heater_boost"))
        boost = int(boost) if boost is not None else None
        if tank is not None and tank >= target:
            plan.actions.append(Action("energy", "hr2201", "heater_auto", 0, 34, "tank_ok_auto", conf))
            plan.notes.append(f"heater Auto (tank >= {target:.0f} C): surplus only")
        elif boost in (1, 2) and aggressive:
            plan.actions.append(Action("energy", "hr2201", "heater_boost", boost, 35, "boost_requested", conf))
            plan.notes.append(f"heater boost={boost} (cold tank)")
        else:
            plan.notes.append("heater: Auto (no boost requested)")

    def _plan_laundry(self, plan, a, ctx, flex_blocked, conf):
        in_window = bool(ctx.get("laundry_in_window"))
        now_state = _num(a.get("laundry_now") if a.get("laundry_now") is not None else ctx.get("laundry_now"))
        target = 1 if (in_window and not flex_blocked) else 0
        if now_state is None or int(now_state) != target:
            plan.actions.append(Action(
                "energy", "hr2209", "laundry", target, 42,
                "in_window" if target else "off", conf))
            why = "in window" if target else ("blocked (low SoC/PV)" if flex_blocked else "outside window")
            plan.notes.append(f"laundry={target}: {why}")
        else:
            plan.notes.append(f"laundry unchanged ({target})")

    # ---------------------------------------------------------------------- AC
    def plan_ac(
        self,
        analysis: Dict[str, Any],
        *,
        zones: Optional[Dict[str, Dict[str, Any]]] = None,
        refs: Optional[Dict[str, float]] = None,
        phases: Optional[Dict[str, str]] = None,
        occupied: Optional[bool] = None,
        now: Optional[datetime] = None,
    ) -> Plan:
        """Plan AC actions: at most one strong action per cycle."""
        a = analysis
        zones, refs, phases = zones or {}, refs or {}, phases or {}
        now = now or datetime.now()
        plan = Plan(ts=now.isoformat(timespec="seconds"))
        conf = float(a.get("confidence") or 0.5)
        plan.confidence = conf
        if occupied is None:
            occupied = a.get("occupied")
        pv, irr = _num(a.get("pv")) or 0.0, _num(a.get("irr")) or 0.0
        t_ext = _num(a.get("t_ext"))
        if t_ext is not None and t_ext > 80:  # sensor delivered in tenths of a degree
            t_ext /= 10.0
        soc = _num(a.get("soc"))
        aggressive = conf >= self.min_conf

        # nobody home and no sun: switch one zone off per cycle
        if occupied is False and pv < 200 and irr < 120:
            for prio, zone in zip((10, 11, 12), AC_ZONES_OFF_WHEN_AWAY):
                if phases.get(zone) == "manual":
                    continue
                if str((zones.get(zone) or {}).get("switch") or "").lower() == "on":
                    plan.actions.append(Action("ac", zone, "off", 0, prio, "away_no_sun_off", conf))
                    plan.notes.append(f"AC off {zone} (away, no sun)")
                    break
            return plan

        if not aggressive:
            plan.notes.append("AC: low confidence, no change")
            return plan
        if soc is not None and soc < self.flex_soc_min and pv < self.flex_pv_min:
            plan.notes.append("AC: flexible loads blocked (low SoC/PV)")
            return plan

        hot = (t_ext is not None and t_ext >= 28) or (irr >= 400 and pv >= 500)
        for prio, zone in zip((20, 21, 22), AC_ZONES_ON):
            if phases.get(zone) == "manual":
                plan.notes.append(f"AC {zone}: manual, skipped")
                continue
            z = zones.get(zone) or {}
            switch = str(z.get("switch") or "").lower()
            sp, ref = _num(z.get("setpoint_c")), _num(refs.get(zone))

            if hot and switch != "on" and pv >= 400:
                plan.actions.append(Action("ac", zone, "on", 1, prio, "hot_pv_on", conf))
                plan.notes.append(f"AC on {zone} (hot + PV)")
                break
            if occupied is True and switch == "on" and t_ext is not None and t_ext < 22 and irr < 150:
                plan.actions.append(Action("ac", zone, "off", 0, prio + 5, "cool_weather_off", conf))
                plan.notes.append(f"AC off {zone} (cool weather)")
                break
            if switch == "on" and ref is not None and sp is not None and abs(sp - ref) >= 1.0:
                new_sp = max(16.0, min(30.0, sp + (1.0 if ref > sp else -1.0)))
                plan.actions.append(Action("ac", zone, "setpoint", new_sp, prio + 10, "toward_ref", conf))
                plan.notes.append(f"AC {zone}: setpoint {sp} -> {new_sp} (ref {ref})")
                break

        plan.actions.sort(key=lambda x: x.priority)
        return plan
