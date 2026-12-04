"""Smoke tests for Work Notes — against the LIVE stack (scripts/smoke.sh). Read-only: they never write to the owner's notes.
A tool switched off in Settings is skipped, not failed (tests/smoke/conftest.py)."""

from conftest import request


def test_health():
    r = request("GET", "/tools/work-notes/health")
    assert r.status == 200 and r.json() == {"ok": True, "tool": "work-notes"}


def test_reads_work_against_the_real_database():
    assert request("GET", "/tools/work-notes/day/2000-01-01").status == 200
    assert request("GET", "/tools/work-notes/summary?start=2000-01-01&end=2000-01-07").status == 200
    assert request("GET", "/tools/work-notes/calendar?month=2000-01").status == 200
    for path in ("settings", "templates", "recurring", "timesheet?start=2000-01-01&end=2000-01-07"):
        assert request("GET", f"/tools/work-notes/{path}").status == 200, path


def test_writes_need_the_header():
    assert request("POST", "/tools/work-notes/items", {"day": "2000-01-01", "text": "smoke"}).status == 403
