#!/usr/bin/env python3
"""Validate a comma-separated service list against the repository allowlist."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from deploy.revpi_guards import (  # noqa: E402
    GuardError,
    allowed_services,
    parse_services,
    refuse_restart_during_blackout,
    repo_root_from,
    validate_services,
)


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--services", default="", help="Comma-separated unit names, in restart order")
    parser.add_argument("--repo", default="", help="Repository root (default: auto-detect)")
    parser.add_argument(
        "--check-blackout",
        action="store_true",
        help="Refuse the list when Europe/Rome local time is inside 01:30-02:30",
    )
    args = parser.parse_args(argv)
    repo = Path(args.repo).resolve() if args.repo else repo_root_from()
    try:
        requested = parse_services(args.services)
        allowlist = allowed_services(repo)
        cleaned = validate_services(requested, allowlist)
        if args.check_blackout:
            refuse_restart_during_blackout(cleaned)
    except GuardError as exc:
        print(f"GUARD: {exc}", file=sys.stderr)
        return 2
    print("allowlist: " + (", ".join(allowlist) if allowlist else "(empty)"))
    print("requested: " + (", ".join(cleaned) if cleaned else "(none)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
