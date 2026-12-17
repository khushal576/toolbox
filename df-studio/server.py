"""
df-studio/server.py

FastAPI app for DataFrame Studio — load a CSV/JSON/XML/Parquet file, apply
pandas transformations through a UI (rename/drop/add column, filter, sort),
inspect it (describe/info/nunique/value_counts), export the result.

Session model: one uuid4 cookie per browser tab; the session itself lives outside the process (roadmap B2 —
metadata in Redis, original DataFrame in S3 storage, see session_store.py), so it survives restarts and works
with several worker processes. Loading a session may download the DataFrame, so it always runs via
asyncio.to_thread (`_session()`). Every mutating endpoint re-derives the current DataFrame by replaying the
session's step list over the original upload; nothing here mutates a DataFrame in place.
Templates are stored in Postgres (templates_store.py).

Every endpoint that calls into pandas (load/step/insight/export/template)
runs that call via asyncio.to_thread — with --workers 1 (pinned, see
../Dockerfile), a synchronous pandas call directly inside an async def
blocks the ONE process's entire event loop for its whole duration, which
on a large file looks exactly like the app hanging (no response, no other
request served, not even a healthcheck) until it finishes. to_thread runs
it on a worker thread instead so the event loop stays free.

Endpoints
---------
GET  /              — the single-page UI
GET  /session       — restore the current session's preview on page load (survives a browser refresh)
POST /load          — upload a file, start a new session
POST /step          — append a transformation step, return new preview
POST /step/check    — run a step WITHOUT committing it (query box "Check" mode)
POST /step/remove   — remove a step by index, return recomputed preview
POST /step/reset    — clear all steps, back to the original upload
POST /preview-mode  — switch the preview grid between head/sample (see engine.Session)
GET  /frame/preview — read-only grid of an added table (?name=); /column-stats?frame=name = its stats
GET  /insight       — describe / info / nunique / value_counts (read-only)
GET  /export        — download the current result as csv/json/parquet
"""

from __future__ import annotations

import asyncio
import io
import os
import shutil
import tempfile
from typing import Any, Optional

from fastapi import FastAPI, Form, Request, Response, UploadFile, File
from fastapi.responses import HTMLResponse, JSONResponse
from pathlib import Path
from pydantic import BaseModel

try:  # package import when mounted inside the toolbox (df_studio.*)
    from df_studio import engine, formula, templates_store
except ImportError:  # flat import when run standalone from within this folder
    import engine
    import formula
    import templates_store

try:  # core/ is a sibling top-level package in the real image (/app/core)
    from core import vault as vault_store
except ImportError:  # standalone dev run from inside this folder: core/ is ../core
    import sys as _sys

    _sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from core import vault as vault_store
from core import lake as lake_store

vault = vault_store.scoped("df-studio")  # Vault scope from manifest.yaml `vault:` (roadmap B7)
lake = lake_store.scoped("df-studio")    # Vault Data tables, `vault: {data: write}` (roadmap L4)
# A table is read fully into pandas — this tool's design — so bigger tables need an explicit "first N rows".
LAKE_MAX_ROWS = int(os.environ.get("DF_STUDIO_LAKE_MAX_ROWS", "1000000"))

app = FastAPI(
    title="DataFrame Studio",
    description="Click-driven pandas: load, transform, and export CSV/JSON/XML/Parquet.",
)

_UI_PATH = Path(__file__).resolve().parent / "ui" / "index.html"
_COOKIE = "df_studio_sid"


class StepRequest(BaseModel):
    type: str
    params: dict[str, Any] = {}


class RemoveRequest(BaseModel):
    index: int


class TemplateNameRequest(BaseModel):
    name: str


class PreviewModeRequest(BaseModel):
    mode: str
    resample: bool = False


class LoadFromLakeRequest(BaseModel):
    workspace: str
    table: str
    limit: Optional[int] = None   # first N rows (asked for when the table is bigger than LAKE_MAX_ROWS)


class SaveToLakeRequest(BaseModel):
    workspace: str
    table: str
    mode: str = "create"


class LoadFromVaultRequest(BaseModel):
    id: str
    name: str


def _session_id(request: Request) -> Optional[str]:
    return request.cookies.get(_COOKIE)


async def _session(request: Request) -> engine.Session:
    """Load the request's session off the event loop (may fetch the DataFrame from storage)."""
    return await asyncio.to_thread(engine.get_session, _session_id(request))


async def _replace_session(request: Request, filename: str, df) -> tuple[str, engine.Session]:
    """Start a new session for a fresh load and delete this browser's previous one (its stored file too)."""
    old = _session_id(request)
    session_id = await asyncio.to_thread(engine.create_session, filename, df)
    if old and old != session_id:
        try:
            await asyncio.to_thread(engine.delete_session, old)
        except Exception:  # noqa: BLE001 - cleanup of the old session must not fail the new load
            pass
    return session_id, await asyncio.to_thread(engine.get_session, session_id)


def _error(exc: Exception, status: int = 400) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": str(exc)})


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def serve_ui() -> HTMLResponse:
    if not _UI_PATH.exists():
        return HTMLResponse(content="<h1>UI not found</h1>", status_code=404)
    return HTMLResponse(content=_UI_PATH.read_text(encoding="utf-8"))


@app.get("/session")
async def get_current_session(request: Request):
    """Restore the current session's preview on page load, if one exists —
    what lets a browser refresh survive instead of losing everything. A
    missing/unknown cookie is the normal "nothing loaded yet" case, not an
    error, so this returns 200 with active=False rather than a banner."""
    try:
        session = await _session(request)
    except engine.StepError:
        return {"active": False}
    df = await asyncio.to_thread(engine.recompute, session)
    preview = engine.build_preview(session, df)
    preview["active"] = True
    return preview


@app.post("/preview-mode")
async def set_preview_mode(body: PreviewModeRequest, request: Request):
    try:
        session = await _session(request)
        return await asyncio.to_thread(engine.set_preview_mode, session, body.mode, resample=body.resample)
    except engine.StepError as exc:
        return _error(exc)


@app.post("/load")
async def load(
    request: Request,
    response: Response,
    file: UploadFile = File(...),
    # CSV/TSV/TXT
    sep: str = Form(""),
    encoding: str = Form("utf-8"),
    header: bool = Form(True),
    nrows: int = Form(0),
    # JSON
    orient: str = Form(""),
    lines: str = Form(""),  # "" = auto-detect, "true"/"false" = explicit
    # XML
    xpath: str = Form(""),
    # Parquet — comma-separated column names, empty = all columns
    columns: str = Form(""),
):
    try:
        content = await file.read()  # Starlette streams this from the network asynchronously already
        df = await asyncio.to_thread(
            engine.load_dataframe,
            file.filename or "upload",
            content,
            sep=sep or None,
            encoding=encoding or "utf-8",
            header=header,
            nrows=nrows if nrows and nrows > 0 else None,
            orient=orient or None,
            lines={"true": True, "false": False}.get(lines),
            xpath=xpath or None,
            columns=[c.strip() for c in columns.split(",") if c.strip()] or None,
        )
        session_id, session = await _replace_session(request, file.filename or "upload", df)
        preview = engine.build_preview(session, df)
    except engine.StepError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001 - surface parser errors (bad csv/xml/etc) to the UI
        return _error(exc)
    response = JSONResponse(content=preview)
    response.set_cookie(_COOKIE, session_id, httponly=True, samesite="lax")
    return response


@app.post("/load/vault")
async def load_from_vault(request: Request, response: Response, body: LoadFromVaultRequest):
    """Load a dataset saved in core.vault (e.g. by duck-lab's or
    sql-studio's "Save/Export to Vault") as a new session, the same way
    /load does for an uploaded file. df-studio already reads every
    upload fully into memory as its own accepted, documented design
    (unlike duck-lab) — this reuses that exact path, just sourcing
    `content` from a decrypted vault blob instead of an HTTP upload."""
    try:
        tmp_path = await asyncio.to_thread(vault.load_dataset_file, body.id)
    except vault.SecretNotFound as exc:
        return _error(exc, status=404)
    try:
        filename = f"{body.name}{tmp_path.suffix}"
        content = await asyncio.to_thread(tmp_path.read_bytes)
    finally:
        tmp_path.unlink(missing_ok=True)
    try:
        df = await asyncio.to_thread(engine.load_dataframe, filename, content)
        session_id, session = await _replace_session(request, filename, df)
        preview = engine.build_preview(session, df)
    except engine.StepError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001 - surface parser errors to the UI
        return _error(exc)
    response = JSONResponse(content=preview)
    response.set_cookie(_COOKIE, session_id, httponly=True, samesite="lax")
    return response


def _lake_status(exc: Exception) -> int:
    if isinstance(exc, lake_store.NotFound):
        return 404
    if isinstance(exc, lake_store.ScopeError):
        return 403
    return 409 if "already exists" in str(exc) else 400


@app.post("/load/lake")
async def load_from_lake(request: Request, body: LoadFromLakeRequest):
    """Load a Vault Data table (roadmap L4) as a new session — exported to Parquet once (DuckDB, streamed), then the
    same pandas load as an upload. Tables over LAKE_MAX_ROWS answer 413 with the row count so the page can offer
    "load the first N rows" instead of silently cutting the table."""
    try:
        t = await asyncio.to_thread(lake.get_table, body.workspace, body.table)
    except (lake_store.LakeError, lake_store.ScopeError) as exc:
        return _error(exc, status=_lake_status(exc))
    limit = min(body.limit, LAKE_MAX_ROWS) if body.limit else None
    if t["row_count"] > LAKE_MAX_ROWS and not limit:
        return JSONResponse(status_code=413, content={
            "error": f"{t['full_name']} has {t['row_count']:,} rows — DataFrame Studio keeps the whole table in memory "
                     f"and loads at most {LAKE_MAX_ROWS:,}.", "row_count": t["row_count"], "max_rows": LAKE_MAX_ROWS})
    tmp_dir = Path(tempfile.mkdtemp(prefix="dfs_lake_"))
    try:
        await asyncio.to_thread(lake.export_table, body.workspace, body.table, tmp_dir / "t.parquet", "parquet", limit)
        content = await asyncio.to_thread((tmp_dir / "t.parquet").read_bytes)
        filename = f"{t['full_name']}.parquet"
        df = await asyncio.to_thread(engine.load_dataframe, filename, content)
        session_id, session = await _replace_session(request, filename, df)
        preview = engine.build_preview(session, df)
    except (lake_store.LakeError, lake_store.ScopeError) as exc:
        return _error(exc, status=_lake_status(exc))
    except Exception as exc:  # noqa: BLE001 - surface parser errors to the UI
        return _error(exc)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    response = JSONResponse(content=preview)
    response.set_cookie(_COOKIE, session_id, httponly=True, samesite="lax")
    return response


class FrameRequest(BaseModel):
    workspace: str = ""
    table: str = ""
    name: str = ""


@app.get("/frame/preview")
async def frame_preview(request: Request, name: str):
    """Grid data of an added table (read-only view next to `df`) — head/sample like the main grid, same cell budget."""
    try:
        session = await _session(request)
        df = await asyncio.to_thread(engine.frame_df, session, name)
        return await asyncio.to_thread(engine.build_frame_preview, session, name, df)
    except (lake_store.LakeError, lake_store.ScopeError) as exc:
        return _error(exc, status=_lake_status(exc))
    except engine.StepError as exc:
        return _error(exc)


@app.get("/column-stats")
async def column_stats(request: Request, column: Optional[str] = None, frame: Optional[str] = None):
    """Stats per column of the current (transformed) DataFrame — the grid's header strip (roadmap L5). With
    ?column=name only that column, plus suggested fixes for it (the header menu, roadmap DF1)."""
    try:
        session = await _session(request)
        if frame:   # an added table: its own stats (no pipeline applied)
            df = await asyncio.to_thread(engine.frame_df, session, frame)
        else:
            df = await asyncio.to_thread(engine.recompute, session)
        if column is None:
            return {"stats": await asyncio.to_thread(engine.column_stats, df), "rows": len(df)}
        if column not in df.columns:
            return _error(ValueError(f"Column not found: {column}"))
        stats = await asyncio.to_thread(engine.column_stats, df, [column])
        suggest = await asyncio.to_thread(engine.suggest_fixes, df[column], stats[column])
        return {"stats": stats, "rows": len(df), "suggest": suggest}
    except engine.StepError as exc:
        return _error(exc)


@app.post("/session/clear")
async def session_clear(request: Request):
    """Unload everything (the Tables list's ✕ on the first table) — the browser starts with no table."""
    await asyncio.to_thread(engine.delete_session, _session_id(request))
    response = JSONResponse({"ok": True})
    response.delete_cookie(_COOKIE)
    return response


@app.post("/frames/add")
async def frames_add(request: Request, body: FrameRequest):
    """Add another Vault Data table by name (roadmap L5) — for the Join step and as a variable in the Query box."""
    try:
        session = await _session(request)
        name = await asyncio.to_thread(engine.add_frame, session, f"{body.workspace}.{body.table}", body.name or None)
        preview = engine.build_preview(session, await asyncio.to_thread(engine.recompute, session))
    except (lake_store.LakeError, lake_store.ScopeError) as exc:
        return _error(exc, status=_lake_status(exc))
    except engine.StepError as exc:
        return _error(exc)
    return JSONResponse({**preview, "added": name})


@app.post("/frames/remove")
async def frames_remove(request: Request, body: FrameRequest):
    try:
        session = await _session(request)
        await asyncio.to_thread(engine.remove_frame, session, body.name)
        return engine.build_preview(session, await asyncio.to_thread(engine.recompute, session))
    except engine.StepError as exc:
        return _error(exc)


@app.post("/export/lake")
async def export_to_lake(request: Request, body: SaveToLakeRequest):
    """Save the transformed DataFrame (every step applied) as a Vault Data table (roadmap L4). 409 = it exists and
    mode is create (the page asks, then sends overwrite)."""
    try:
        session = await _session(request)
        df = await asyncio.to_thread(engine.recompute, session)
    except engine.StepError as exc:
        return _error(exc)
    tmp_dir = Path(tempfile.mkdtemp(prefix="dfs_lake_"))
    try:
        out = tmp_dir / "t.parquet"
        fixed_cols = await asyncio.to_thread(engine.to_parquet_safe, df, out, index=False)
        t = await asyncio.to_thread(lambda: lake.write_table(
            body.workspace, body.table, [out], mode=body.mode, create_workspace_if_missing=True,
            source={"kind": "df-studio", "file": session.filename, "steps": len(session.steps)}))
    except (lake_store.LakeError, lake_store.ScopeError) as exc:
        return _error(exc, status=_lake_status(exc))
    except Exception as exc:  # noqa: BLE001 - e.g. a column pyarrow can't store
        return _error(exc)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    resp: dict[str, Any] = {"ok": True, "table": t}
    if fixed_cols:
        resp["warning"] = (f"Saved as text: {', '.join(fixed_cols)} — these columns mix types pyarrow can't "
                            "store as a single number/date type. Use 'Change type → text' on them to avoid this note.")
    return JSONResponse(resp)


@app.post("/step")
async def add_step(body: StepRequest, request: Request):
    try:
        session = await _session(request)
        df, notes = await asyncio.to_thread(engine.apply_step_ex, session, body.type, body.params)
        preview = engine.build_preview(session, df)
    except engine.StepError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)
    preview["warnings"] = notes   # roadmap DF1: "12 values couldn't be converted…"
    return preview


@app.post("/step/check")
async def check_step(body: StepRequest, request: Request):
    """Run a step and return what it WOULD produce, without adding it to the
    pipeline — lets the query box's Check mode iterate before committing."""
    try:
        session = await _session(request)
        df, code, notes = await asyncio.to_thread(engine.run_step, session, body.type, body.params)
        preview = engine.build_preview(session, df)
    except engine.StepError as exc:
        return _error(exc)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)
    preview["committed"] = False
    preview["warnings"] = notes
    preview["code"] = code   # the real pandas this step would add — shown in the check panel
    return preview


@app.post("/step/remove")
async def remove_step(body: RemoveRequest, request: Request):
    try:
        session = await _session(request)
        df = await asyncio.to_thread(engine.remove_step, session, body.index)
        return engine.build_preview(session, df)
    except Exception as exc:  # noqa: BLE001 — incl. "a later step needs this one" (nothing was changed)
        return _error(exc)


class ToggleRequest(BaseModel):
    index: int
    enabled: bool


class MoveRequest(BaseModel):
    index: int
    direction: str


@app.post("/step/toggle")
async def toggle_step(body: ToggleRequest, request: Request):
    """Turn a step off / on without deleting it (roadmap DF1). Refused (400, nothing changed) when a later step needs it."""
    try:
        session = await _session(request)
        df = await asyncio.to_thread(engine.toggle_step, session, body.index, body.enabled)
        return engine.build_preview(session, df)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@app.post("/step/move")
async def move_step(body: MoveRequest, request: Request):
    """Move a step one place up / down (roadmap DF1). Refused (400, nothing changed) when the order would break a step."""
    try:
        session = await _session(request)
        df = await asyncio.to_thread(engine.move_step, session, body.index, body.direction)
        return engine.build_preview(session, df)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@app.get("/formula/help")
async def formula_help():
    """The functions the formula bar accepts (name + one-line help) — drives the page's autocomplete and help list."""
    return {"functions": formula.function_help()}


@app.post("/step/reset")
async def reset_steps(request: Request):
    try:
        session = await _session(request)
        df = await asyncio.to_thread(engine.reset_steps, session)  # clears the list + saves to Redis
        return engine.build_preview(session, df)
    except engine.StepError as exc:
        return _error(exc)


@app.get("/insight")
async def insight(request: Request, kind: str, column: Optional[str] = None):
    try:
        session = await _session(request)
        df = await asyncio.to_thread(engine.recompute, session)
        return await asyncio.to_thread(engine.compute_insight, df, kind, column)
    except engine.StepError as exc:
        return _error(exc)


@app.get("/script")
async def script(request: Request):
    try:
        session = await _session(request)
    except engine.StepError as exc:
        return _error(exc)
    return {"script": engine.generate_script(session)}


@app.get("/template/list")
async def list_templates():
    return {"templates": await asyncio.to_thread(templates_store.list_templates)}


@app.post("/template/save")
async def save_template(body: TemplateNameRequest, request: Request):
    try:
        session = await _session(request)
        if not session.steps:
            return _error(ValueError("Pipeline is empty — nothing to save."))
        await asyncio.to_thread(templates_store.save_template, body.name,
                                [st for st in session.steps if st.get("enabled", True) is not False])
    except (engine.StepError, ValueError) as exc:
        return _error(exc)
    return {"templates": await asyncio.to_thread(templates_store.list_templates)}


@app.post("/template/apply")
async def apply_template(body: TemplateNameRequest, request: Request):
    try:
        session = await _session(request)
        template_steps = await asyncio.to_thread(templates_store.get_template, body.name)
        df, errors = await asyncio.to_thread(engine.apply_template, session, template_steps)
        preview = engine.build_preview(session, df)
    except (engine.StepError, ValueError) as exc:
        return _error(exc)
    preview["template_errors"] = errors
    return preview


@app.post("/template/delete")
async def delete_template(body: TemplateNameRequest):
    await asyncio.to_thread(templates_store.delete_template, body.name)
    return {"templates": await asyncio.to_thread(templates_store.list_templates)}


_EXPORT_MEDIA_TYPES = {"csv": "text/csv", "json": "application/json", "parquet": "application/octet-stream"}
_VALID_JSON_ORIENTS = {"split", "records", "index", "columns", "values", "table"}


@app.get("/export")
async def export(
    request: Request,
    format: str = "csv",
    # CSV
    sep: str = ",",
    index: bool = False,
    # JSON
    orient: str = "records",
    date_format: str = "iso",
    indent: int = 0,
    # Parquet
    compression: str = "snappy",
):
    if format not in _EXPORT_MEDIA_TYPES:
        return _error(ValueError(f"Unsupported export format '{format}'."))
    if format == "json" and orient not in _VALID_JSON_ORIENTS:
        return _error(ValueError(f"Unsupported JSON orient '{orient}'."))
    try:
        session = await _session(request)
        df = await asyncio.to_thread(engine.recompute, session)
    except engine.StepError as exc:
        return _error(exc)

    buf = io.BytesIO()
    try:
        if format == "csv":
            await asyncio.to_thread(df.to_csv, buf, index=index, sep=sep or ",")
        elif format == "json":
            await asyncio.to_thread(
                df.to_json, buf, orient=orient, date_format=date_format or "iso", indent=(indent or None)
            )
        else:  # parquet
            comp = None if compression in ("", "none") else compression
            await asyncio.to_thread(engine.to_parquet_safe, df, buf, index=index, compression=comp)
    except Exception as exc:  # noqa: BLE001 - e.g. a multi-character CSV separator, bad compression codec
        return _error(exc)
    media_type = _EXPORT_MEDIA_TYPES[format]
    buf.seek(0)
    stem = session.filename.rsplit(".", 1)[0] if "." in session.filename else session.filename
    filename = f"{stem}.{format}"
    return Response(
        content=buf.read(),
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
