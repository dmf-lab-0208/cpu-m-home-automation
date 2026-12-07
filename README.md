# cpu_m — home automation (overview)

This repository is a **public overview only**. The controller code stays private.

**cpu_m** is the automation system of my house in Melissano, in southern Italy. It runs on a Revolution Pi (Linux, Modbus) and controls energy, air conditioning, blinds, lighting, irrigation and security. Machine learning sits at the core: the house predicts instead of only reacting.

Public device scripts (Shelly) are in [shelly-scripts](https://github.com/dmf-lab-0208/shelly-scripts). I write about the work on [X / @Dmf0208](https://x.com/Dmf0208).

## Architecture

```mermaid
flowchart TB
  subgraph Field["House plant"]
    PV["PV and battery"]
    AC["AC units"]
    BL["10 blinds"]
    LI["Lighting"]
    IR["Irrigation — orchard and hedges"]
    HW["Hot water"]
  end

  subgraph Devices["Field devices"]
    SH["Shelly devices<br/>relays, meters, presence"]
    UF["UniFi Protect<br/>presence and cameras"]
    TA["TA UVR + irradiance sensor"]
    CMI["TA C.M.I.<br/>Modbus gateway"]
  end

  RP["Revolution Pi — cpu_m<br/>Linux, Modbus"]

  subgraph ML["Prediction"]
    EML["Energy ML pipeline"]
    GATE["Predictive AC gate<br/>corrected P50 PV forecast"]
    TH["Thermal building models"]
    ARB["Energy arbiter<br/>validated in shadow mode"]
  end

  subgraph Team["How it is built"]
    GB["Grok Build — small tagged lots"]
    BOTS["Grok Bot team"]
  end

  PV --> CMI
  TA --> CMI
  CMI -->|"Modbus"| RP
  SH --> RP
  UF --> RP
  EML --> GATE
  GATE --> RP
  TH --> RP
  ARB --> RP
  RP --> AC
  RP --> BL
  RP --> LI
  RP --> IR
  RP --> HW
  SH -.-> LI
  GB --> RP
  BOTS --> GB
```

The C.M.I. is the bridge between Technische Alternative controllers (UVR, irradiance, plant I/O) and the RevPi. Measurements used by the energy ML stack are taken from the C.M.I. over **Modbus** (the C.M.I. also exposes a JSON API; Modbus is the path used in production here). AC units are switched with a predictive gate: a start is allowed from a corrected P50 PV forecast, so surplus solar is stored as cold or heat. A newer energy arbiter is run in **shadow mode** first and compared to real data before it is allowed to write setpoints.

Lighting at the house is a mix of Shelly devices (scenes, night mode, presence, meters) and UniFi presence. A separate night passage light, triggered by a UniFi Protect webhook with a sun-based night window, also runs on a Shelly at a second home in Toulouse — that script is public.

Irrigation of the orchard and hedges is scheduled from the TA irradiance sensor, weather and heatwave rules, not from the public garden-irrigation Shelly script (that one is a standalone vegetable-garden controller).

This overview deliberately omits addresses, IP ranges, credentials, webhook URLs and alarm internals.

## Technische Alternative — Techny

Alongside the RevPi I program TA devices with **Techny**, a Grok Bot specialised in TAPPS2 and C.M.I. work (UVR610, C.M.I., SLE10 and related modules). Programs are assembled in TAPPS2, checked in the official simulator, and exported as `.dat` before they are loaded on a controller.

That work includes:

- hammam control on an UVR610 with an SLE10
- an outdoor *bisse* (irrigation channel) on an UVR610
- C.M.I. integration, including the JSON API and the Modbus map toward the RevPi
- the irradiance sensor that feeds irrigation at this house

The same toolchain is used on other UVR610 / C.M.I. plant-room and spa installations. Those programs are not published here.

## Workflow

All of the RevPi code is written with **Grok Build** and shipped in small tagged lots. Each lot is reviewed, merged and deployed with a backup and a log check. A lot is not merged or deployed without my explicit OK.

A team of more than 20 specialised **Grok Bots** supports that loop:

- domain experts for energy, blinds, lighting, security, irrigation and thermal modelling
- **Techny**, for Technische Alternative programming
- two code auditors, who review every branch (and the public Shelly scripts)
- an ops bot that deploys to the RevPi
- a chief bot that dispatches the work

## What is not in this repository

- The RevPi source, configs and Modbus maps
- Network diagrams with real addresses
- TA `.dat` / TAPPS2 projects (they stay with the installations they belong to)
- Secrets, tokens, and anything that would describe how the alarm is armed or disarmed
