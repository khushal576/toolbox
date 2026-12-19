"""
slide-viewer/server.py

PowerPoint / OpenDocument slides -> PDF + slide pictures, fully offline. The page posts the raw file to /convert; LibreOffice
(in this image) makes the PDF, pdftoppm makes one JPEG per slide, and both come back in ONE answer. Nothing is kept: the temp
dir is deleted after every request, so no request depends on an earlier one.

A slide file can come from anyone, so the converters run as `nobody`, with an empty environment (this container's environment
holds the database URL and the Vault key) and with macros and outside links switched off.
"""

from __future__ import annotations

import asyncio
import base64
import os
import shutil
import signal
import tempfile
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse

app = FastAPI(title="Slide Viewer", description="Offline PowerPoint viewer.")

UI_PATH = Path(__file__).resolve().parent / "ui" / "index.html"
MAX_BYTES = 100 * 1024 * 1024
MAX_SLIDES = 400                 # pictures only; the PDF always has every slide
TIMEOUT = 180                    # seconds per converter
WIDTH = 1600                     # pixels per slide picture
NOBODY = 65534
_SLOT = asyncio.Semaphore(1)     # one LibreOffice at a time: the container has 1 GB

ZIP, OLE = b"PK\x03\x04", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
KINDS = {".pptx": ZIP, ".ppsx": ZIP, ".potx": ZIP, ".pptm": ZIP, ".odp": ZIP, ".ppt": OLE, ".pps": OLE}

PROFILE = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="BlockUntrustedRefererLinks" oor:op="fuse"><value>true</value></prop></item>
</oor:items>
"""


class ConvertError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def check_file(name: str, data: bytes) -> str:
    """The extension to use, or ConvertError when this is not a slide file we can open."""
    ext = Path(name).suffix.lower()
    if ext not in KINDS:
        raise ConvertError(415, "Please choose a .ppt, .pptx, .pps, .ppsx or .odp file.")
    if not data:
        raise ConvertError(400, "The file is empty.")
    if data.startswith(KINDS[ext]):
        return ext
    if data.startswith(OLE):     # Office wraps a password-protected .pptx in this older container
        raise ConvertError(422, "This file has a password, or it is an old .ppt with the wrong name. "
                                "Remove the password, or rename it to .ppt, and try again.")
    raise ConvertError(422, f"This does not look like a real {ext} file. It may be damaged.")


async def run(cmd: list[str], work: Path) -> int:
    if os.getuid() == 0:         # setpriv, not Popen's user=: uvicorn's uvloop refuses that argument
        cmd = ["setpriv", f"--reuid={NOBODY}", f"--regid={NOBODY}", "--clear-groups", "--no-new-privs", "--", *cmd]
    proc = await asyncio.create_subprocess_exec(
        *cmd, cwd=work, env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(work), "TMPDIR": str(work), "LANG": "C.UTF-8"},
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True)
    try:
        return await asyncio.wait_for(proc.wait(), TIMEOUT)
    except asyncio.TimeoutError:
        raise ConvertError(408, f"This file took longer than {TIMEOUT} seconds to convert, so it was stopped.") from None
    finally:
        if proc.returncode is None:          # timeout, or the browser went away: soffice starts children, stop them all
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await proc.wait()


async def convert(data: bytes, ext: str) -> dict:
    with tempfile.TemporaryDirectory(prefix="slides-") as tmp:
        work = Path(tmp)
        deck, pdf, user = work / f"deck{ext}", work / "deck.pdf", work / "profile" / "user"
        deck.write_bytes(data)
        user.mkdir(parents=True)
        (user / "registrymodifications.xcu").write_text(PROFILE, encoding="utf-8")
        if os.getuid() == 0:
            for p in (work, *work.rglob("*")):
                os.chown(p, NOBODY, NOBODY)
        await run(["soffice", f"-env:UserInstallation=file://{work}/profile", "--headless", "--norestore",
                   "--convert-to", "pdf", "--outdir", str(work), str(deck)], work)
        if not pdf.is_file():                # soffice answers 0 even when it could not open the file
            raise ConvertError(422, "LibreOffice could not open this file. It may be damaged or have a password.")
        if await run(["pdftoppm", "-jpeg", "-jpegopt", "quality=85", "-scale-to-x", str(WIDTH), "-scale-to-y", "-1",
                      "-l", str(MAX_SLIDES), str(pdf), str(work / "slide")], work) != 0:
            raise ConvertError(500, "The slide pictures could not be made.")
        pictures = sorted(work.glob("slide-*.jpg"), key=lambda p: int(p.stem.split("-")[1]))
        return {"pdf": base64.b64encode(pdf.read_bytes()).decode(),
                "slides": [base64.b64encode(p.read_bytes()).decode() for p in pictures],
                "limited": len(pictures) >= MAX_SLIDES}


@app.get("/", response_class=HTMLResponse)
async def home() -> HTMLResponse:
    return HTMLResponse(UI_PATH.read_text(encoding="utf-8"))


@app.get("/health")
async def health() -> JSONResponse:
    ready = bool(shutil.which("soffice") and shutil.which("pdftoppm"))
    return JSONResponse({"ok": True, "tool": "slide-viewer", "converter": ready})


@app.post("/convert")
async def convert_deck(request: Request, name: str = "") -> JSONResponse:
    """Body = the raw file bytes; ?name= is only used for its extension."""
    try:
        if not (shutil.which("soffice") and shutil.which("pdftoppm")):
            raise ConvertError(503, "LibreOffice is not installed in this image. Rebuild Toolbox.")
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > MAX_BYTES:
                raise ConvertError(413, "The file is too large (100 MB limit).")
        ext = check_file(name, bytes(data[:16]))
        async with _SLOT:
            return JSONResponse(await convert(bytes(data), ext))
    except ConvertError as exc:
        return JSONResponse({"error": exc.message}, status_code=exc.status)
