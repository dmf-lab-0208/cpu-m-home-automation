#!/usr/bin/env python3
"""Verify irrigation coils 2000-2002 are False before a service restart.

The RevPi is a Modbus TCP slave. This script uses the same reader as the
published modules: cpu_m.modbus_image.ModbusImageReader.read_coils, with
addresses taken from cpu_m.modbus_catalog (domain irrigation). Connection
parameters come from config.yaml keys modbus.host, modbus.port, modbus.unit_id
(see config.example.yaml). Coil values are reported only as True/False.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cpu_m.config import load_config  # noqa: E402
from cpu_m.modbus_catalog import by_domain  # noqa: E402
from cpu_m.modbus_image import ModbusImageReader  # noqa: E402
from deploy.revpi_guards import (  # noqa: E402
    GuardError,
    assert_not_protected,
    production_root,
)


def irrigation_coil_addrs() -> List[int]:
    return [reg.addr for reg in by_domain("irrigation") if reg.kind == "coil"]


def coil_is_false(value: Any) -> bool:
    return value in (False, 0, "0", "false", "False")


def evaluate_irrigation_coils(image: Mapping[int, Any], addrs: Iterable[int] | None = None) -> None:
    wanted = list(addrs if addrs is not None else irrigation_coil_addrs())
    if not wanted:
        raise GuardError("modbus catalog has no irrigation coils")
    missing = [addr for addr in wanted if addr not in image]
    if missing:
        raise GuardError(f"irrigation coils missing from the Modbus image: {missing}")
    active = [addr for addr in wanted if not coil_is_false(image[addr])]
    if active:
        raise GuardError(
            "irrigation is running; coils that are not False: "
            + ", ".join(str(addr) for addr in active)
        )


def modbus_settings(config_path: Path) -> Dict[str, Any]:
    assert_not_protected(config_path)
    if config_path.name != "config.yaml":
        raise GuardError("Modbus settings are read only from config.yaml")
    if not config_path.is_file():
        raise GuardError(f"missing {config_path}: cannot read Modbus host/port/unit_id")
    cfg = load_config(config_path)
    modbus = cfg.get("modbus") or {}
    host = modbus.get("host")
    if not host or host == "MODBUS_HOST":
        raise GuardError("config.yaml modbus.host is missing or still the example placeholder")
    return {
        "host": str(host),
        "port": int(modbus.get("port", 502)),
        "unit_id": int(modbus.get("unit_id", 1)),
    }


async def read_live_image(settings: Mapping[str, Any]) -> Dict[int, Any]:
    reader = ModbusImageReader(
        host=str(settings["host"]),
        port=int(settings["port"]),
        unit_id=int(settings["unit_id"]),
    )
    try:
        image = await reader.read_all()
    finally:
        await reader.close()
    if not reader.last_ok:
        raise GuardError(f"Modbus image read failed: {reader.last_error or 'unknown error'}")
    return image


def check_from_config(config_path: Path) -> None:
    settings = modbus_settings(config_path)
    image = asyncio.run(read_live_image(settings))
    evaluate_irrigation_coils(image)
    addrs = irrigation_coil_addrs()
    print("irrigation coils " + ", ".join(str(a) for a in addrs) + " are False")


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        default=str(production_root() / "config.yaml"),
        help="Path to production config.yaml (never secrets.yaml)",
    )
    args = parser.parse_args(argv)
    try:
        check_from_config(Path(args.config))
    except GuardError as exc:
        print(f"GUARD: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
