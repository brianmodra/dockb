"""Tests for when the Makefile runs the security scan by itself."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SCANS = ("audit_python", "audit_npm", "scan_source", "scan_secret_history", "scan_secret_files")
_CHECKS = ("sort", "check_static_typing", "detect_cycles", "lint", "test")
_RECORD = ".last_clean_security_scan"
_DAY = 24 * 60 * 60


@pytest.fixture(name="checkout")
def _checkout(tmp_path: Path) -> Path:
    """A directory with the real Makefile, whose checks and scans only note that they ran."""
    shutil.copy(_REPO_ROOT / "Makefile", tmp_path / "real.mk")
    (tmp_path / ".env").touch()
    stubs = "".join(f"{name}:\n\t@echo {name} >> ran; test ! -e fail_{name}\n" for name in (*_CHECKS, *_SCANS))
    (tmp_path / "Makefile").write_text(f"include real.mk\n{stubs}", encoding="utf-8")
    return tmp_path


def _make(checkout: Path, *targets: str) -> tuple[int, list[str]]:
    """Run make in *checkout* and return its exit code and what ran, in order."""
    (checkout / "ran").unlink(missing_ok=True)
    # The variables an outer make sets would change how this one runs.
    environment = {name: value for name, value in os.environ.items() if name not in ("MAKEFLAGS", "MAKELEVEL", "MFLAGS")}
    result = subprocess.run(["make", *targets], cwd=checkout, env=environment, capture_output=True, check=False)
    ran = checkout / "ran"
    return result.returncode, ran.read_text(encoding="utf-8").split() if ran.exists() else []


def _record_scan(checkout: Path, age_in_seconds: float) -> None:
    record = checkout / _RECORD
    record.touch()
    then = time.time() - age_in_seconds
    os.utime(record, (then, then))


def test_make_scans_after_the_other_checks_when_no_clean_scan_is_recorded(checkout: Path) -> None:
    code, ran = _make(checkout)
    assert code == 0
    assert ran[: len(_CHECKS)] == list(_CHECKS)
    assert sorted(ran[len(_CHECKS) :]) == sorted(_SCANS)


def test_make_does_not_scan_again_within_a_week_of_a_clean_scan(checkout: Path) -> None:
    _make(checkout)
    assert _make(checkout) == (0, list(_CHECKS))
    _record_scan(checkout, 7 * _DAY - 60)
    assert _make(checkout) == (0, list(_CHECKS))


def test_make_scans_again_a_week_after_the_last_clean_scan(checkout: Path) -> None:
    _record_scan(checkout, 7 * _DAY + 60)
    _code, ran = _make(checkout)
    assert set(_SCANS) <= set(ran)
    assert _make(checkout) == (0, list(_CHECKS))


@pytest.mark.parametrize("scan", _SCANS)
def test_a_scan_with_a_finding_fails_make_and_is_repeated_next_time(checkout: Path, scan: str) -> None:
    (checkout / f"fail_{scan}").touch()
    for _ in range(2):
        code, ran = _make(checkout)
        assert code != 0
        assert set(_SCANS) <= set(ran), "one finding must not hide what the other scans find"


def test_a_failed_check_is_reported_before_any_scan_runs(checkout: Path) -> None:
    (checkout / "fail_test").touch()
    code, ran = _make(checkout)
    assert code != 0
    assert not set(_SCANS) & set(ran)


def test_a_clean_scan_run_by_hand_counts(checkout: Path) -> None:
    assert _make(checkout, "security")[0] == 0
    assert _make(checkout) == (0, list(_CHECKS))


def test_a_scan_run_by_hand_does_not_wait_until_it_is_due(checkout: Path) -> None:
    _record_scan(checkout, 60)
    assert sorted(_make(checkout, "security")[1]) == sorted(_SCANS)


def test_a_finding_in_a_scan_run_by_hand_leaves_the_old_record(checkout: Path) -> None:
    _record_scan(checkout, 8 * _DAY)
    (checkout / "fail_scan_source").touch()
    assert _make(checkout, "-k", "security")[0] != 0
    assert set(_SCANS) <= set(_make(checkout)[1])


def test_git_ignores_the_record() -> None:
    assert subprocess.run(["git", "check-ignore", "-q", _RECORD], cwd=_REPO_ROOT, check=False).returncode == 0
