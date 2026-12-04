"""Text Editor → Convert (data formats): text-editor/ui/convert.js — the exact file the page loads — run by node through
text_editor_convert_cases.js (CSV/TSV/JSON/JSON Lines/XML/YAML, exact numbers, errors with lines, 50k rows), plus the
server routes that serve it."""

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def test_converters_in_node():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    r = subprocess.run([node, str(REPO / "tests" / "unit" / "text_editor_convert_cases.js")], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and r.stdout.startswith("OK"), r.stdout + r.stderr


def test_compare_line_diff_in_node():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    r = subprocess.run([node, str(REPO / "tests" / "unit" / "text_editor_linediff_cases.js")], capture_output=True, text=True, timeout=300)
    assert r.returncode == 0 and r.stdout.startswith("OK"), r.stdout + r.stderr


def _app():
    spec = importlib.util.spec_from_file_location("text_editor_server_conv", REPO / "text-editor" / "server.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.app


def test_server_serves_convert_files():
    from fastapi.testclient import TestClient
    c = TestClient(_app())
    r = c.get("/convert.js")
    assert r.status_code == 200 and "javascript" in r.headers["content-type"] and "no-cache" in r.headers["cache-control"]
    assert "export function convert(" in r.text
    r = c.get("/vendor/convert-bundle.js")
    assert r.status_code == 200 and "javascript" in r.headers["content-type"] and "immutable" in r.headers["cache-control"]
    r = c.get("/linediff.js")
    assert r.status_code == 200 and "javascript" in r.headers["content-type"] and "no-cache" in r.headers["cache-control"]
    assert "export function lineDiff(" in r.text
    for b in ("docx-bundle.js", "mammoth-bundle.js"):
        r = c.get("/vendor/" + b)
        assert r.status_code == 200 and "immutable" in r.headers["cache-control"]
    page = c.get("/").text
    assert 'import { lineDiff } from "./linediff.js?v=' in page and 'id="convName"' in page
    assert 'id="btnConvert"' in page and "./convert.js?v=" in page
