#!/usr/bin/env python3
"""Compile and import every published cpu_m module. Does not install packages."""

from __future__ import annotations

import argparse
import importlib
import py_compile
import sys
from pathlib import Path
from typing import List


MODULES = (
    "cpu_m",
    "cpu_m.blinds",
    "cpu_m.circadian",
    "cpu_m.config",
    "cpu_m.decision_engine",
    "cpu_m.horizon_forecast",
    "cpu_m.modbus_catalog",
    "cpu_m.modbus_image",
    "cpu_m.solar",
)


def compile_tree(root: Path) -> None:
    for path in sorted(root.rglob("*.py")):
        if any(part in {".git", ".venv", "venv", "__pycache__"} for part in path.parts):
            continue
        py_compile.compile(str(path), doraise=True)


def import_modules() -> None:
    for name in MODULES:
        importlib.import_module(name)


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, help="Tree that contains src/cpu_m")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    src = root / "src"
    if not (src / "cpu_m").is_dir():
        print(f"GUARD: {root} does not contain src/cpu_m", file=sys.stderr)
        return 2
    sys.path.insert(0, str(src))
    try:
        compile_tree(root)
        import_modules()
    except Exception as exc:
        print(f"GUARD: Python import/syntax check failed: {exc}", file=sys.stderr)
        return 2
    print(f"Python import/syntax check passed for {root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
