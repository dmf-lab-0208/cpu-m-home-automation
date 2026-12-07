# Architecture

This document describes how cpu_m is put together and why. The modules in `src/cpu_m/` are the pure-logic layer; the I/O and web layers of the full system are not published here.

## Layers

```mermaid
flowchart TB
  subgraph L1["1. Field"]
    D1["Inverter, battery, meters"]
    D2["TA controllers and sensors"]
    D3["Shelly relays"]
  end
  subgraph L2["2. Gateway"]
    G1["TA C.M.I.<br/>writes measurements, reads commands"]
  end
  subgraph L3["3. Controller (RevPi)"]
    M["Modbus slave datastore"]
    R["Reader: modbus_image"]
    S["Snapshot {address: value}"]
    P["Decision modules<br/>(pure functions)"]
    X["Executors"]
  end
  D1 --> G1
  D2 --> G1
  G1 <-->|"Modbus TCP"| M
  M --> R --> S --> P --> X
  X --> M
  X --> D3
```

1. **Field.** Inverter and battery, meters, TA controllers with an irradiance sensor, Shelly relays.
2. **Gateway.** A Technische Alternative C.M.I. collects values from the TA bus and writes them into Modbus holding registers. It also reads command registers back.
3. **Controller.** The RevPi runs a Modbus TCP slave. Services read an *image* of that slave (a few contiguous blocks, [`modbus_image.py`](../src/cpu_m/modbus_image.py)), build a snapshot, and call pure decision functions. Executors apply the resulting plans.

The C.M.I. also exposes a JSON API; Modbus is the path used here because it is symmetric (measurements in, commands out) and cheap to poll.

## The register map

[`modbus_catalog.py`](../src/cpu_m/modbus_catalog.py) is the single source of truth for registers:

| Field | Meaning |
| --- | --- |
| `kind` | `coil` or `hr` (holding register) |
| `direction` | who writes it: the controller or the gateway |
| `scale` | multiplier from raw integer to engineering unit (for example 0.1 for tenths of a degree) |
| `signed` | 16-bit two's complement, used for grid power (+ import, − export) |
| `timeout_min` | safety timeout the consumer enforces (irrigation, UV treatment) |

`validate_catalog()` checks for duplicates, and the reader derives its read blocks from the catalog, so adding a register is a one-line change that the tests then cover.

## Decision flow

```mermaid
flowchart LR
  S["Snapshot<br/>SoC, PV, irradiance, grid,<br/>temperatures, occupancy"] --> F["horizon_forecast<br/>6 h PV / load / SoC"]
  F --> C["Context<br/>UV slot, laundry window,<br/>tank temperature"]
  S --> E["decision_engine.plan()"]
  C --> E
  E --> PL["Plan<br/>actions sorted by priority<br/>notes, blocked reasons"]
  PL --> EX["Executor"]
  PL --> LOG["Log: every action has a reason"]
```

### Horizon forecast

For each of the next six hours:

- `PV[0]` is the measured PV power; `PV[h > 0]` is forecast irradiance times a learned irradiance-to-PV factor.
- `LOAD` is a learned hourly baseload plus comfort loads plus flexible loads. For hour 0, a live total-load reading replaces the estimate, so AC is not counted twice.
- The residual first charges the battery (up to a charge cap), then goes to the water heater. A surplus below the export floor is ignored.
- A deficit discharges the battery, and the model stops discharging near the minimum state of charge (higher when nobody is home).
- If the irradiance forecast is missing but PV is producing, a bell-shaped profile is synthesised from the live PV value, so the trajectory does not collapse to zero.

### Decision engine

Priorities across the whole house, highest first: safety, presence, lighting, irrigation, energy, blinds. The engine here covers the energy part:

- flexible loads are blocked when SoC and PV are both low;
- below the confidence threshold, aggressive actions are limited;
- UV treatment runs once a day, in a learned slot, outside a midday quiet window when someone is home;
- the water heater boosts only when someone is home and the tank is cold, otherwise it stays on Auto and takes surplus only;
- laundry follows a computed window;
- irrigation can shift to another slot under an overcast sky;
- AC switches at most one zone per cycle and skips zones in manual mode.

### Blinds

[`blinds.py`](../src/cpu_m/blinds.py) answers one question: what should an automatic blind do now? Rules are floors on the closed percentage, ordered by priority: wind and rain, shower, away, occupied-night, morning reference, solar shading (using [`solar.py`](../src/cpu_m/solar.py) to know whether a facade is in the sun), otherwise open. Manual overrides and presence simulation are handled by the caller, which keeps this function stateless.

## Design rules

- **Pure decisions, separate executors.** Decisions return plans; only executors write.
- **Explain every action.** Each `Action` carries a reason string, and the plan carries notes.
- **Shadow first.** New logic runs next to the old one, logging what it would do, until it matches real data.
- **Floors beat targets.** Protection rules can only raise a closed percentage.
- **Fail visible.** Reader errors are recorded in `last_error`; an empty image is not treated as a valid state.
- **Safety timeouts live next to the register.** Irrigation and UV have a maximum run time in the catalog.

## Testing

`pytest -q` runs the unit tests without any hardware: the Modbus reader is tested against a fake client (including the `slave=` / `device_id=` pymodbus fallback), the sun model against known seasonal behaviour, and the decision functions against small snapshots.
