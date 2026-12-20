from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from deploy.check_irrigation_coils import (
    coil_is_false,
    evaluate_irrigation_coils,
    irrigation_coil_addrs,
)
from deploy.file_sync import should_deploy
from deploy.revpi_guards import (
    GuardError,
    allowed_services,
    discover_repo_services,
    in_restart_blackout,
    parse_services,
    refuse_restart_during_blackout,
    validate_services,
)

ROME = ZoneInfo("Europe/Rome")
REPO = Path(__file__).resolve().parents[1]


def test_irrigation_coils_come_from_the_catalog():
    assert irrigation_coil_addrs() == [2000, 2001, 2002]


def test_irrigation_coils_must_all_be_false():
    evaluate_irrigation_coils({2000: 0, 2001: False, 2002: 0})
    with pytest.raises(GuardError, match="irrigation is running"):
        evaluate_irrigation_coils({2000: 0, 2001: 1, 2002: 0})
    with pytest.raises(GuardError, match="missing"):
        evaluate_irrigation_coils({2000: 0, 2001: 0})


def test_coil_false_values():
    assert coil_is_false(False)
    assert coil_is_false(0)
    assert not coil_is_false(True)
    assert not coil_is_false(1)


def test_public_excerpt_publishes_no_systemd_units():
    assert discover_repo_services(REPO) == []
    assert allowed_services(REPO) == []


def test_energy_web_is_hard_blocked():
    with pytest.raises(GuardError, match="hard-blocked"):
        validate_services(["energy_web"], ["energy_web"])


def test_unknown_service_is_rejected():
    with pytest.raises(GuardError, match="not on the allowlist"):
        validate_services(["modbus_image"], allowed_services(REPO))


def test_empty_service_list_is_allowed():
    assert parse_services("") == []
    assert validate_services([], []) == []


def test_restart_blackout_europe_rome():
    inside = datetime(2026, 12, 20, 1, 45, tzinfo=ROME)
    edge_start = datetime(2026, 12, 20, 1, 30, tzinfo=ROME)
    edge_end = datetime(2026, 12, 20, 2, 30, tzinfo=ROME)
    outside = datetime(2026, 12, 20, 2, 31, tzinfo=ROME)
    assert in_restart_blackout(inside)
    assert in_restart_blackout(edge_start)
    assert in_restart_blackout(edge_end)
    assert not in_restart_blackout(outside)
    refuse_restart_during_blackout([], inside)
    with pytest.raises(GuardError, match="01:30"):
        refuse_restart_during_blackout(["any"], inside)
    refuse_restart_during_blackout(["any"], outside)


def test_protected_and_local_files_are_not_deployed():
    assert not should_deploy(Path("irrigation.yaml"))
    assert not should_deploy(Path("secrets.yaml"))
    assert not should_deploy(Path("revpi_pw.txt"))
    assert not should_deploy(Path("config.yaml"))
    assert should_deploy(Path("src/cpu_m/modbus_catalog.py"))
