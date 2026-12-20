# cpu_m — home automation (code excerpts and architecture)

[![tests](https://img.shields.io/badge/tests-73%20passing-brightgreen)](tests/)
[![python](https://img.shields.io/badge/python-3.10%2B-blue)](requirements.txt)
[![license](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)

**cpu_m** is the automation system of my house in southern Italy. A Revolution Pi (RevPi, Linux) controls energy, air conditioning, blinds, lighting, irrigation and security. Measurements and commands travel over **Modbus**, through a Technische Alternative C.M.I. gateway. The system predicts instead of only reacting: a short-horizon PV / battery / load forecast decides when flexible loads may run.

This repository publishes **a few self-contained modules** taken from the production code, plus the architecture. It is not the whole system (see [What is not here](#what-is-not-here)). The modules were translated to English and cleaned: addresses, coordinates, credentials and personal details are replaced by example values in [`config.example.yaml`](config.example.yaml). The logic is the production logic; the numbers are example values.

Related: device scripts for Shelly relays are in [shelly-scripts](https://github.com/dmf-lab-0208/shelly-scripts). I post about the work on [X / @Dmf0208](https://x.com/Dmf0208).

## Architecture

```mermaid
flowchart LR
  subgraph Plant["House plant"]
    PV["PV + battery<br/>(hybrid inverter)"]
    HW["Hot water tank<br/>+ surplus heater"]
    AC["Air conditioning"]
    BL["Blinds"]
    LI["Lighting"]
    IR["Irrigation"]
  end

  subgraph Field["Field devices"]
    SH["Shelly relays<br/>and meters"]
    TA["TA controllers<br/>+ irradiance sensor"]
    CMI["TA C.M.I.<br/>Modbus gateway"]
  end

  subgraph Core["RevPi: cpu_m services"]
    IMG["modbus_image<br/>reads the register map"]
    FC["horizon_forecast<br/>6 h PV / load / SoC"]
    DE["decision_engine<br/>plan = actions + notes"]
    BLD["blinds<br/>pure decision function"]
    SOL["solar<br/>sun position, facades"]
    CIR["circadian<br/>light curve"]
    EXE["executors<br/>write registers, call devices"]
  end

  PV --> CMI
  TA --> CMI
  CMI <-->|"Modbus TCP"| IMG
  IMG --> FC --> DE
  SOL --> BLD
  SOL --> CIR
  DE --> EXE
  BLD --> EXE
  CIR --> EXE
  EXE --> CMI
  EXE --> SH
  CMI --> HW
  CMI --> IR
  SH --> AC
  SH --> LI
  EXE --> BL
```

Every decision module is a **pure function of a snapshot**: it reads values, returns a plan with a reason for each action, and never writes to hardware. Separate executors apply the plans. That makes the logic easy to test, to replay on logged data, and to run in *shadow mode* (decide, log, but do not act) before it is allowed to write setpoints. More in [docs/architecture.md](docs/architecture.md).

## What the modules do

| Module | What it does |
| --- | --- |
| [`solar.py`](src/cpu_m/solar.py) | Sun elevation and azimuth from latitude, longitude and time; sunrise and sunset; whether a facade is in direct sun. |
| [`circadian.py`](src/cpu_m/circadian.py) | Brightness and colour-temperature target following the sun: dawn, day, dusk, evening, night. |
| [`blinds.py`](src/cpu_m/blinds.py) | Blind position as a pure function with explicit priorities: wind and rain protection, shower floors, away mode, solar shading. |
| [`horizon_forecast.py`](src/cpu_m/horizon_forecast.py) | Hour-by-hour six-hour balance of PV, load and battery state of charge, including flexible loads (water treatment, laundry, irrigation). |
| [`decision_engine.py`](src/cpu_m/decision_engine.py) | Turns a measurement snapshot into a priority-sorted action plan for energy and air conditioning, with confidence gating and an explanation for each action. |
| [`modbus_catalog.py`](src/cpu_m/modbus_catalog.py), [`modbus_image.py`](src/cpu_m/modbus_image.py) | Typed register map (scale, sign, direction, timeouts) and an async pymodbus reader that reads the map in contiguous blocks. |

Behaviours worth reading in the code:

- **Flexible loads are gated.** Nothing optional starts when the battery is low and PV is weak.
- **Confidence gating.** Below a confidence threshold the engine limits aggressive actions and says so in its notes.
- **Floors, not overrides.** Protection rules (wind, rain, shower, away) raise a minimum closed percentage; they never lower a stronger target.
- **Signed 16-bit registers** are decoded explicitly, because the gateway sends two's complement and pymodbus returns 0 to 65535.

## How I build with Grok

I use the Grok tools together:

- **Grok Build TUI** (the new terminal interface) and **Grok CLI**: the RevPi code is written with Grok Build, in small tagged lots.
- **Grok Bot**: a team of about twenty specialised agents. There are domain experts (energy, blinds, lighting, irrigation, security), an ops agent that deploys, and agents that audit code. A chief agent dispatches the work.
- **Grok on the web and in the mobile apps**, alongside the terminal tools.

The loop around a change:

1. **Lot.** One lot is one small, tagged change with a written brief and tests.
2. **Review.** A separate audit agent reviews every branch and gives a verdict. A failed audit sends the lot back with a correction prompt; the corrected lot is audited again.
3. **Merge.** I approve each merge myself.
4. **Deploy.** The ops agent backs up the target, deploys, and checks the logs. Nothing is deployed without my explicit OK.
5. **Shadow, then act.** New decision logic runs in shadow mode against real data before it writes anything.

The tests in this repository are the same kind of tests the audits ask for: small, behaviour-focused, and run on every lot.

## Stack

- Python 3, `asyncio`, [pymodbus](https://github.com/pymodbus-dev/pymodbus) (Modbus TCP), PyYAML, pytest
- Revolution Pi (Linux) as controller; Modbus slave on the RevPi, Technische Alternative C.M.I. as master
- Shelly devices for relays and meters, UniFi for presence and cameras
- Grok Build TUI, Grok CLI, Grok Bot, Grok on the web and mobile

## Repository structure

```text
cpu-m-home-automation/
├── README.md
├── LICENSE
├── config.example.yaml        placeholder site, facades, Modbus, thresholds
├── requirements.txt
├── pytest.ini
├── docs/
│   ├── architecture.md        data flow, decision priorities, design rules
│   └── deploy-self-hosted-runner.md  RevPi self-hosted deploy (French)
├── src/cpu_m/
│   ├── solar.py               sun position, facade exposure
│   ├── circadian.py           lighting curve
│   ├── blinds.py              blind decision (pure function)
│   ├── horizon_forecast.py    6 h PV / load / SoC balance
│   ├── decision_engine.py     energy and AC action plans
│   ├── modbus_catalog.py      register map
│   ├── modbus_image.py        async Modbus reader
│   └── config.py              YAML loader
└── tests/                     73 unit tests, no hardware needed
```

## Run the tests

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pytest -q
```

Self-hosted deploy onto the RevPi is documented in French in [`docs/deploy-self-hosted-runner.md`](docs/deploy-self-hosted-runner.md). The GitHub Actions workflows **Deploy RevPi cpu_m** and **Rollback RevPi cpu_m** are manual, default to a dry run, and refuse to restart any unit until a real `*.service` file is published in this repository.

A quick look at the decision engine:

```python
from cpu_m.decision_engine import DecisionEngine

plan = DecisionEngine().plan(
    {"soc": 60, "pv": 4200, "irr": 700, "hour": 15, "confidence": 0.8, "grid": -300},
    occupied=True,
    ctx={"uv_slot_ok": True, "tank_c": 50},
)
for action in plan.actions:
    print(action.priority, action.target, action.kind, action.value, action.reason)
```

## What is not here

- The full RevPi services, web pages and machine-learning pipeline
- The complete Modbus map; only energy, weather and irrigation registers are listed, and no presence, security or lighting registers
- Network details, credentials, webhook URLs, and anything about how the alarm is armed or disarmed
- Technische Alternative `.dat` / TAPPS2 programs (they stay with the installations they belong to)

## License

[MIT](LICENSE), dmf-lab-0208. This code controls real equipment; test on the bench before you let it write to anything.
