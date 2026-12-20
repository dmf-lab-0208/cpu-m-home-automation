"""Production safety guards for cpu_m deploys onto the RevPi.

Every name, path, register and config key used here is taken from this
repository or from the production constraints supplied for Casa Melissano.
"""

from __future__ import annotations

import os
import re
from datetime import datetime, time
from pathlib import Path
from typing import Iterable, List, Sequence
from zoneinfo import ZoneInfo

# Live tree named for this deploy. Not published in the public excerpt.
PRODUCTION_ROOT = Path("/home/pi/revpi-melissano")
BACKUP_PARENT = Path("/home/pi")
SITE_TIMEZONE = "Europe/Rome"

# Restart blackout, inclusive, in SITE_TIMEZONE.
BLACKOUT_START = time(1, 30)
BLACKOUT_END = time(2, 30)

# Hard-blocked even if a unit file later appears in the repository.
BLOCKED_SERVICES = frozenset({"energy_web"})

# Never read, display, overwrite, or modify these files.
PROTECTED_FILENAMES = frozenset(
    {
        "irrigation.yaml",
        "secrets.yaml",
        "revpi_pw.txt",
    }
)

# Local production files that stay on the RevPi and are never copied from git.
LOCAL_ONLY_FILENAMES = frozenset(
    {
        "config.yaml",
        ".env",
    }
)

FORBIDDEN_COMMAND_PATTERNS = (
    r"(^|[\s;|&])pip(\s|$)",
    r"(^|[\s;|&])pip3(\s|$)",
    r"git\s+reset\b",
    r"git\s+rebase\b",
    r"git\s+push\b",
    r"git\s+stash\b",
    r"git\s+commit\s+--amend\b",
    r"git\s+amend\b",
)

SERVICE_NAME_RE = re.compile(r"^[A-Za-z0-9_.@-]+$")
LOT_RE = re.compile(r"^[A-Za-z0-9._-]+$")


class GuardError(Exception):
    """A production safety guard refused the requested action."""


def repo_root_from(start: Path | None = None) -> Path:
    here = (start or Path(__file__)).resolve()
    if here.is_file():
        here = here.parent
    for candidate in [here, *here.parents]:
        if (candidate / "src" / "cpu_m" / "modbus_catalog.py").is_file():
            return candidate
    raise GuardError("cannot locate the cpu_m repository root")


def discover_repo_services(repo_root: Path) -> List[str]:
    """Return systemd unit names published as *.service files in the repo."""
    names: List[str] = []
    for path in sorted(repo_root.rglob("*.service")):
        if any(part in {".git", ".venv", "venv", "__pycache__"} for part in path.parts):
            continue
        names.append(path.stem)
    return names


def load_allowlist_file(path: Path) -> List[str]:
    if not path.is_file():
        return []
    names: List[str] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        names.append(line)
    return names


def allowed_services(repo_root: Path) -> List[str]:
    """Allowlist = unit files in the repo, optionally narrowed by the text file.

    A name listed in deploy/allowed-services.txt is kept only when a matching
    *.service file exists in the repository. energy_web is never allowed.
    """
    published = set(discover_repo_services(repo_root))
    listed = load_allowlist_file(repo_root / "deploy" / "allowed-services.txt")
    if listed:
        chosen = [name for name in listed if name in published]
    else:
        chosen = sorted(published)
    return [name for name in chosen if name not in BLOCKED_SERVICES]


def parse_services(raw: str) -> List[str]:
    if raw is None:
        return []
    parts = [item.strip() for item in str(raw).split(",")]
    return [item for item in parts if item]


def validate_services(requested: Sequence[str], allowlist: Sequence[str]) -> List[str]:
    allowed = set(allowlist)
    cleaned: List[str] = []
    seen = set()
    for name in requested:
        if not SERVICE_NAME_RE.match(name):
            raise GuardError(f"invalid service name: {name!r}")
        if name in BLOCKED_SERVICES:
            raise GuardError(f"service {name} is hard-blocked and must never be restarted")
        if name not in allowed:
            published = ", ".join(allowlist) if allowlist else "(none published in this repository)"
            raise GuardError(
                f"service {name} is not on the allowlist of units found in the repository: {published}"
            )
        if name in seen:
            raise GuardError(f"service {name} is listed more than once")
        seen.add(name)
        cleaned.append(name)
    return cleaned


def now_in_rome(now: datetime | None = None) -> datetime:
    tz = ZoneInfo(SITE_TIMEZONE)
    if now is None:
        return datetime.now(tz)
    if now.tzinfo is None:
        return now.replace(tzinfo=tz)
    return now.astimezone(tz)


def in_restart_blackout(now: datetime | None = None) -> bool:
    current = now_in_rome(now).time()
    return BLACKOUT_START <= current <= BLACKOUT_END


def refuse_restart_during_blackout(services: Sequence[str], now: datetime | None = None) -> None:
    if not services:
        return
    current = now_in_rome(now)
    if in_restart_blackout(current):
        raise GuardError(
            "service restart refused between 01:30 and 02:30 "
            f"{SITE_TIMEZONE} (now {current.strftime('%H:%M:%S %Z')})"
        )


def is_protected_path(path: Path | str) -> bool:
    name = Path(path).name
    return name in PROTECTED_FILENAMES


def is_local_only_path(path: Path | str) -> bool:
    name = Path(path).name
    return name in LOCAL_ONLY_FILENAMES or name.startswith(".env.")


def assert_not_protected(path: Path | str) -> None:
    if is_protected_path(path):
        raise GuardError(f"refusing to read, display, overwrite, or modify {Path(path).name}")


def sanitize_lot(lot: str, fallback: str) -> str:
    value = (lot or "").strip() or fallback
    if not LOT_RE.match(value):
        raise GuardError("lot label may only contain letters, digits, dot, underscore, and dash")
    return value


def backup_dir_for(lot: str, parent: Path = BACKUP_PARENT) -> Path:
    return parent / f"bak-{lot}"


def scan_text_for_forbidden_commands(text: str, source: str) -> None:
    for pattern in FORBIDDEN_COMMAND_PATTERNS:
        if re.search(pattern, text):
            raise GuardError(f"{source} contains a forbidden deploy command matching {pattern}")


def scan_files_for_forbidden_commands(paths: Iterable[Path]) -> None:
    for path in paths:
        assert_not_protected(path)
        scan_text_for_forbidden_commands(path.read_text(encoding="utf-8"), str(path))


def production_root() -> Path:
    override = os.environ.get("REVPI_PRODUCTION_ROOT")
    return Path(override) if override else PRODUCTION_ROOT


def backup_parent() -> Path:
    override = os.environ.get("REVPI_BACKUP_PARENT")
    return Path(override) if override else BACKUP_PARENT
