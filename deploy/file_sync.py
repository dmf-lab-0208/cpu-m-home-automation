#!/usr/bin/env python3
"""Copy tracked release files onto the RevPi tree, with backup and rollback.

Protected files (irrigation.yaml, secrets.yaml, revpi_pw.txt) are never read,
displayed, overwritten, or modified. Local-only files such as config.yaml stay
on the RevPi.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Iterable, List

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from deploy.revpi_guards import (  # noqa: E402
    GuardError,
    assert_not_protected,
    backup_dir_for,
    backup_parent,
    is_local_only_path,
    is_protected_path,
    production_root,
    sanitize_lot,
)


SKIP_DIR_NAMES = {".git", ".venv", "venv", "__pycache__", ".pytest_cache"}


def git_tracked_files(source_root: Path) -> List[Path]:
    result = subprocess.run(
        ["git", "-C", str(source_root), "ls-files", "-z"],
        check=True,
        capture_output=True,
    )
    files: List[Path] = []
    for raw in result.stdout.split(b"\0"):
        if not raw:
            continue
        rel = Path(raw.decode("utf-8"))
        files.append(rel)
    return files


def should_deploy(rel: Path) -> bool:
    if any(part in SKIP_DIR_NAMES for part in rel.parts):
        return False
    if is_protected_path(rel) or is_local_only_path(rel):
        return False
    return True


def copy_release(
    source_root: Path,
    dest_root: Path,
    backup_dir: Path,
    dry_run: bool,
) -> List[str]:
    planned: List[str] = []
    for rel in git_tracked_files(source_root):
        if not should_deploy(rel):
            continue
        src = source_root / rel
        dst = dest_root / rel
        assert_not_protected(src)
        assert_not_protected(dst)
        planned.append(str(rel))
        if dry_run:
            action = "update" if dst.exists() else "create"
            print(f"dry-run {action}: {rel}")
            continue
        if dst.exists():
            backup_target = backup_dir / rel
            backup_target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dst, backup_target)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        print(f"deployed: {rel}")
    if not dry_run:
        manifest = backup_dir / "MANIFEST.txt"
        backup_dir.mkdir(parents=True, exist_ok=True)
        manifest.write_text("\n".join(planned) + ("\n" if planned else ""), encoding="utf-8")
        print(f"backup directory: {backup_dir}")
    return planned


def restore_backup(backup_dir: Path, dest_root: Path, dry_run: bool) -> List[str]:
    if not backup_dir.is_dir():
        raise GuardError(f"backup directory not found: {backup_dir}")
    restored: List[str] = []
    for path in sorted(backup_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(backup_dir)
        if rel.name == "MANIFEST.txt":
            continue
        if is_protected_path(rel) or is_local_only_path(rel):
            continue
        assert_not_protected(path)
        target = dest_root / rel
        assert_not_protected(target)
        restored.append(str(rel))
        if dry_run:
            print(f"dry-run restore: {rel}")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        print(f"restored: {rel}")
    return restored


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    deploy = sub.add_parser("deploy")
    deploy.add_argument("--source", required=True)
    deploy.add_argument("--dest", default=str(production_root()))
    deploy.add_argument("--lot", default="")
    deploy.add_argument("--dry-run", action="store_true")

    rollback = sub.add_parser("rollback")
    rollback.add_argument("--backup", required=True)
    rollback.add_argument("--dest", default=str(production_root()))
    rollback.add_argument("--dry-run", action="store_true")

    args = parser.parse_args(argv)
    try:
        if args.cmd == "deploy":
            lot = sanitize_lot(args.lot, os.environ.get("GITHUB_RUN_ID", "manual"))
            backup = backup_dir_for(lot, backup_parent())
            copy_release(Path(args.source), Path(args.dest), backup, args.dry_run)
        else:
            restore_backup(Path(args.backup), Path(args.dest), args.dry_run)
    except GuardError as exc:
        print(f"GUARD: {exc}", file=sys.stderr)
        return 2
    except subprocess.CalledProcessError as exc:
        print(f"GUARD: git ls-files failed: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
