"""Smoke tests for Slide Viewer against the LIVE stack (scripts/smoke.sh). A tool switched off in Settings is skipped."""

import pytest

from conftest import request


@pytest.mark.parametrize("tool", ["slide-viewer"])
def test_converter_is_in_the_image(tool):
    r = request("GET", f"/tools/{tool}/health")
    assert r.status == 200 and r.json() == {"ok": True, "tool": tool, "converter": True}
