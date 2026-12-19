"""Slide Viewer: file checks and converter handling, without LibreOffice (fakes)."""

import asyncio
import importlib.util
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

spec = importlib.util.spec_from_file_location("slide_viewer_server", Path(__file__).resolve().parents[2] / "slide-viewer" / "server.py")
sv = importlib.util.module_from_spec(spec)
sys.modules["slide_viewer_server"] = sv
spec.loader.exec_module(sv)

PPTX = sv.ZIP + b"x" * 20


@pytest.mark.parametrize("name,data,status", [
    ("a.pdf", PPTX, 415), ("noext", PPTX, 415), ("a.pptx", b"", 400), ("a.pptx", b"hello", 422), ("a.pptx", sv.OLE, 422), ("a.ppt", PPTX, 422)])
def test_bad_files_are_refused(name, data, status):
    with pytest.raises(sv.ConvertError) as e:
        sv.check_file(name, data)
    assert e.value.status == status


def test_good_files():
    assert sv.check_file("My Deck.PPTX", PPTX) == ".pptx"
    assert sv.check_file("old.ppt", sv.OLE) == ".ppt"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(sv.shutil, "which", lambda n: "/usr/bin/" + n)
    return TestClient(sv.app)


def test_convert_returns_pdf_and_slides_in_order(client, monkeypatch):
    async def fake(cmd, work):
        if cmd[0] == "soffice":
            (work / "deck.pdf").write_bytes(b"%PDF")
        else:
            for n in (10, 2, 1):
                (work / f"slide-{n}.jpg").write_bytes(str(n).encode())
        return 0
    monkeypatch.setattr(sv, "run", fake)
    d = client.post("/convert?name=a.pptx", content=PPTX).json()
    assert sv.base64.b64decode(d["pdf"]) == b"%PDF"
    assert [sv.base64.b64decode(s) for s in d["slides"]] == [b"1", b"2", b"10"]


def test_no_pdf_is_a_clear_error(client, monkeypatch):
    async def fake(cmd, work):
        return 0
    monkeypatch.setattr(sv, "run", fake)
    r = client.post("/convert?name=a.pptx", content=PPTX)
    assert r.status_code == 422 and "could not open" in r.json()["error"]


def test_too_large(client, monkeypatch):
    monkeypatch.setattr(sv, "MAX_BYTES", 10)
    assert client.post("/convert?name=a.pptx", content=PPTX).status_code == 413


def test_converters_get_no_secrets_and_are_stopped_on_timeout(tmp_path, monkeypatch):
    monkeypatch.setenv("TOOLBOX_VAULT_KEY", "secret")
    asyncio.run(sv.run(["sh", "-c", "env > out.txt"], tmp_path))
    assert "TOOLBOX" not in (tmp_path / "out.txt").read_text()
    monkeypatch.setattr(sv, "TIMEOUT", 0.2)
    with pytest.raises(sv.ConvertError) as e:
        asyncio.run(sv.run(["sh", "-c", "sleep 30"], tmp_path))
    assert e.value.status == 408
