"""
Work Notes — the owner's daily notes and work log (created 2026-11-30 from tools/_template).

One "item" is one bullet on one day. Three kinds:
  done  — work I did (the default); counts in the time totals
  todo  — a checkbox; an open to-do keeps showing on later days ("still open") until it is ticked.
          A ticked to-do counts as work done on the day it was ticked (`checked_on`), not the day it was written.
  note  — a plain note (meeting notes, ideas); its time counts too if you give one
Every item may have optional `minutes` (typed as "1h 30m", "90", "1.5h" — the page converts) and #tags in its text
(found by the server, kept lower-case in `tags`). A timer can run on one item at a time: stopping it adds the elapsed
minutes. Deleting is a soft delete (Undo); deleted items are purged after 30 days.

Endpoints (the page uses relative paths). Writes need the header `X-Work-Notes: 1` (blocks other websites — a CORS
"non-simple" request; Toolbox sends no CORS headers). Reads are plain GETs so the AI helper can call them (manifest `ai:`).
  GET    /                        the page
  GET    /health
  GET    /day/{day}               items of the day + open to-dos from earlier days + total minutes
  GET    /calendar?month=YYYY-MM  {day: {count, minutes, open}} for the month picker
  GET    /summary?start=&end=     per-day work, totals per day and per tag (week view, standup, AI)
  GET    /search?query=&tag=          newest first, at most 200
  GET    /tags                    every tag with how often it is used
  GET    /export?format=md|json   everything (a backup / to paste elsewhere)
  POST   /items                   {day, kind, text, minutes?, due?, priority?}
  PATCH  /items/{id}              {text?, kind?, minutes?, day?, checked?, checked_on?, due?, priority?}
  POST   /items/{id}/move         {dir: "up"|"down"}
  POST   /items/{id}/timer        {action: "start"|"stop"}   starting one timer stops any other
  DELETE /items/{id}              soft delete
  POST   /items/{id}/restore      undo a delete
  GET    /timesheet?start=&end=&detail=items|tags   CSV download (time counts under the FIRST #tag of a bullet)
  GET    /settings · PUT /settings                   ticket link pattern, end-of-day reminder
  GET    /templates · POST /templates · PUT|DELETE /templates/{id} · POST /templates/{id}/apply {day}
  GET    /recurring · POST /recurring · PATCH|DELETE /recurring/{id} · POST /recurring/run {today}
To-dos may have `due` (a day) and `priority` (1 high, 2 medium, 3 low). A repeating to-do rule makes ONE to-do on its latest
due day (≤ today) — and none while the previous one it made is still open, so missed days never pile up.
Dates are the browser's local calendar days (YYYY-MM-DD) — the container runs in UTC, so the page always sends the day.
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
import threading
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse

from core.state.sqlstore import SqlStore

app = FastAPI(title="Work Notes")

HERE = Path(__file__).resolve().parent
UI_PATH = HERE / "ui" / "index.html"
HEADER = "x-work-notes"
KINDS = ("done", "todo", "note")
MAX_TEXT = 2000
MAX_MINUTES = 24 * 60
TAG_RE = re.compile(r"(?<![\w&])#([A-Za-z0-9][\w-]{0,39})")
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
PURGE_AFTER = timedelta(days=30)
MAX_RANGE_DAYS = 366
NO_STORE = {"Cache-Control": "no-store"}

DB_PATH = HERE.parent / "data" / "work-notes" / "notes.db"
_SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY,
    day TEXT NOT NULL,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    minutes INTEGER,
    tags TEXT NOT NULL DEFAULT '',
    checked INTEGER NOT NULL DEFAULT 0,
    checked_on TEXT,
    timer_started TEXT,
    position REAL NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS items_day ON items (day);
CREATE INDEX IF NOT EXISTS items_checked_on ON items (checked_on);
CREATE TABLE IF NOT EXISTS recurring (
    id TEXT PRIMARY KEY,
    text TEXT NOT NULL,
    rule TEXT NOT NULL,
    days TEXT NOT NULL DEFAULT '',
    priority INTEGER,
    start_day TEXT NOT NULL,
    last_day TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS templates (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""
# Columns added after the first release (2026-11-30): ADD COLUMN IF NOT EXISTS on the live table — never edit the CREATE above for them.
_ADD_COLUMNS = {"items": {"due": "TEXT", "priority": "INTEGER", "recurring_id": "TEXT"}}
STORE = SqlStore("work_notes", sqlite_path=DB_PATH, ddl=_SCHEMA, add_columns=_ADD_COLUMNS)
_init_lock = threading.Lock()
_ready = False

COLS = ("id, day, kind, text, minutes, tags, checked, checked_on, timer_started, position, created_at, updated_at, "
        "due, priority, recurring_id")
PRIORITIES = {1: "high", 2: "medium", 3: "low"}
RULES = ("daily", "weekdays", "weekly", "monthly")
MAX_TEMPLATES, MAX_TEMPLATE_LINES, MAX_RECURRING = 50, 50, 100
DEFAULT_SETTINGS = {"ticket_url": "", "reminder_on": False, "reminder_time": "17:30", "reminder_weekdays_only": True}


def _store() -> SqlStore:
    """Create the table on first use (not at import: a database that is still starting must not break the page)."""
    global _ready
    if not _ready:
        with _init_lock:
            if not _ready:
                STORE.init()
                _ready = True
    return STORE


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


# ---------------------------------------------------------------- validation helpers
def check_day(value: object, field: str = "day") -> str:
    if not isinstance(value, str) or not DAY_RE.match(value):
        raise HTTPException(400, f"{field} must be a date like 2026-11-30.")
    try:
        date.fromisoformat(value)
    except ValueError:
        raise HTTPException(400, f"{field} is not a real date.")
    return value


def check_text(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise HTTPException(400, "Write something first.")
    value = value.strip()
    if len(value) > MAX_TEXT:
        raise HTTPException(400, f"A bullet can be at most {MAX_TEXT} characters.")
    return value


def check_minutes(value: object) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_MINUTES:
        raise HTTPException(400, f"Time must be whole minutes between 0 and {MAX_MINUTES}.")
    return value or None


def check_kind(value: object) -> str:
    if value not in KINDS:
        raise HTTPException(400, f"kind must be one of {', '.join(KINDS)}.")
    return value  # type: ignore[return-value]


def tags_of(text: str) -> str:
    """'#Acme fix #db-migration' → ' acme db-migration ' (padded, so LIKE '% tag %' finds whole tags)."""
    seen: list[str] = []
    for t in TAG_RE.findall(text):
        t = t.lower()
        if t not in seen:
            seen.append(t)
    return f" {' '.join(seen)} " if seen else ""


def _guard(request: Request) -> None:
    if request.headers.get(HEADER) != "1":
        raise HTTPException(403, "Missing X-Work-Notes header.")


def check_priority(value: object) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool) or value not in PRIORITIES:
        raise HTTPException(400, "priority must be 1 (high), 2 (medium), 3 (low) or empty.")
    return value  # type: ignore[return-value]


def check_due(value: object) -> Optional[str]:
    return None if value in (None, "") else check_day(value, "due")


def _public(row: dict) -> dict:
    out = {k: row[k] for k in ("id", "day", "kind", "text", "minutes", "checked_on", "timer_started", "position", "created_at", "updated_at",
                               "due", "priority", "recurring_id")}
    out["checked"] = bool(row["checked"])
    out["tags"] = row["tags"].split()
    return out


def effective_day(item: dict) -> str:
    """The day an item counts on: a ticked to-do counts on the day it was ticked."""
    if item["kind"] == "todo" and item["checked"] and item.get("checked_on"):
        return item["checked_on"]
    return item["day"]


def todo_order(item: dict) -> tuple:
    """Open to-dos: highest priority first, then the earliest due date, then the oldest."""
    return (item["priority"] or 9, item["due"] or "9999-99-99", item["day"], item["position"])


def _get(con, item_id: str) -> dict:
    row = con.execute(f"SELECT {COLS} FROM items WHERE id = ? AND deleted_at IS NULL", (item_id,)).fetchone()
    if not row:
        raise HTTPException(404, "That bullet no longer exists (deleted, or another tab changed it).")
    return row


def _next_position(con, day: str) -> float:
    row = con.execute("SELECT MAX(position) AS p FROM items WHERE day = ? AND deleted_at IS NULL", (day,)).fetchone()
    return float(row["p"] or 0) + 1


def _stop_timer(con, row: dict, now: datetime) -> None:
    started = datetime.fromisoformat(row["timer_started"])
    elapsed = max(1, math.ceil((now - started).total_seconds() / 60))
    minutes = min(MAX_MINUTES, (row["minutes"] or 0) + elapsed)
    con.execute("UPDATE items SET minutes = ?, timer_started = NULL, updated_at = ? WHERE id = ?", (minutes, _iso(now), row["id"]))


async def _json(request: Request) -> dict:
    body = await request.body()
    if len(body) > 64 * 1024:
        raise HTTPException(413, "Too much data in one request.")
    try:
        data = json.loads(body or b"{}")
    except ValueError:
        raise HTTPException(400, "Body must be JSON.")
    if not isinstance(data, dict):
        raise HTTPException(400, "Body must be a JSON object.")
    return data


# ---------------------------------------------------------------- page + health
@app.get("/", include_in_schema=False)
async def home() -> FileResponse:
    return FileResponse(UI_PATH, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})


@app.get("/health")
async def health() -> JSONResponse:
    return JSONResponse({"ok": True, "tool": "work-notes"})


# ---------------------------------------------------------------- reads
@app.get("/day/{day}")
def get_day(day: str) -> JSONResponse:
    check_day(day)
    with _store().connect() as con:
        items = [_public(r) for r in con.execute(
            f"SELECT {COLS} FROM items WHERE deleted_at IS NULL AND day = ? ORDER BY position", (day,))]
        # to-dos written on an earlier day: still open, or ticked on this day
        older = [_public(r) for r in con.execute(
            f"SELECT {COLS} FROM items WHERE deleted_at IS NULL AND kind = 'todo' AND day < ? "
            "AND (checked = 0 OR checked_on = ?) ORDER BY day, position", (day, day))]
    carried = sorted((i for i in older if not i["checked"]), key=todo_order)
    finished_here = [i for i in older if i["checked"]]
    counted = [i for i in items if effective_day(i) == day] + finished_here
    return JSONResponse({"day": day, "items": items, "carried": carried, "finished_here": finished_here,
                         "total_minutes": sum(i["minutes"] or 0 for i in counted)}, headers=NO_STORE)


@app.get("/calendar")
def calendar(month: str) -> JSONResponse:
    if not re.match(r"^\d{4}-\d{2}$", month or ""):
        raise HTTPException(400, "month must look like 2026-11.")
    first = check_day(month + "-01", "month")
    y, m = int(month[:4]), int(month[5:])
    last = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)).isoformat()
    days: dict[str, dict] = {}
    with _store().connect() as con:
        rows = con.execute(
            f"SELECT {COLS} FROM items WHERE deleted_at IS NULL AND "
            "((day >= ? AND day <= ?) OR (checked_on >= ? AND checked_on <= ?))", (first, last, first, last)).fetchall()
    for r in rows:
        if first <= r["day"] <= last:
            d = days.setdefault(r["day"], {"count": 0, "minutes": 0, "open": 0})
            d["count"] += 1
            if r["kind"] == "todo" and not r["checked"]:
                d["open"] += 1
        eff = effective_day(r)
        if first <= eff <= last:
            days.setdefault(eff, {"count": 0, "minutes": 0, "open": 0})["minutes"] += r["minutes"] or 0
    return JSONResponse({"month": month, "days": days}, headers=NO_STORE)


def main_tag(item: dict) -> str:
    """Time counts under a bullet's FIRST #tag only, so per-tag totals add up to the real total."""
    return item["tags"][0] if item["tags"] else "(no tag)"


def build_summary(rows: list[dict], start: str, end: str) -> dict:
    """Work per day (done + notes + ticked to-dos, on the day they count), totals per day and per tag, open to-dos."""
    days: dict[str, dict] = {}
    cur = date.fromisoformat(start)
    while cur.isoformat() <= end:
        days[cur.isoformat()] = {"items": [], "minutes": 0}
        cur += timedelta(days=1)
    by_tag: dict[str, int] = {}
    open_todos = []
    for r in rows:
        item = _public(r)
        if item["kind"] == "todo" and not item["checked"]:
            if item["day"] <= end:
                open_todos.append(item)
            continue
        eff = effective_day(item)
        if eff not in days:
            continue
        days[eff]["items"].append(item)
        mins = item["minutes"] or 0
        days[eff]["minutes"] += mins
        t = main_tag(item)
        by_tag[t] = by_tag.get(t, 0) + mins
    for d in days.values():
        d["items"].sort(key=lambda i: (i["day"], i["position"]))
    return {"start": start, "end": end, "days": days,
            "total_minutes": sum(d["minutes"] for d in days.values()),
            "done_count": sum(1 for d in days.values() for i in d["items"] if i["kind"] != "note"),
            "minutes_by_tag": dict(sorted(by_tag.items(), key=lambda kv: (-kv[1], kv[0]))),
            "open_todos": sorted(open_todos, key=todo_order)}


def _range_rows(start: Optional[str], end: Optional[str]) -> tuple[str, str, list]:
    """Check a day range (default: this week, Monday–Sunday, server calendar) and load every row the summary needs."""
    if not start and not end:
        today = date.today()
        start = (today - timedelta(days=today.weekday())).isoformat()
        end = (date.fromisoformat(start) + timedelta(days=6)).isoformat()
    start, end = check_day(start, "start"), check_day(end or start, "end")
    if end < start:
        raise HTTPException(400, "end is before start.")
    if (date.fromisoformat(end) - date.fromisoformat(start)).days >= MAX_RANGE_DAYS:
        raise HTTPException(400, f"At most {MAX_RANGE_DAYS} days at once.")
    with _store().connect() as con:
        rows = con.execute(
            f"SELECT {COLS} FROM items WHERE deleted_at IS NULL AND ((day >= ? AND day <= ?) OR (checked_on >= ? AND checked_on <= ?) "
            "OR (kind = 'todo' AND checked = 0))", (start, end, start, end)).fetchall()
    return start, end, rows


@app.get("/summary")
def summary(start: Optional[str] = None, end: Optional[str] = None) -> JSONResponse:
    """Default: this week (Monday–Sunday, server calendar). The page always sends start and end."""
    start, end, rows = _range_rows(start, end)
    return JSONResponse(build_summary(rows, start, end), headers=NO_STORE)


def _csv_cell(value: object) -> object:
    """A cell starting with = + - @ would run as a formula in Excel: prefix it with a quote."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


@app.get("/timesheet")
def timesheet(start: Optional[str] = None, end: Optional[str] = None, detail: str = "items"):
    """CSV for a timesheet. detail=items: one row per bullet; detail=tags: one row per day and main tag."""
    if detail not in ("items", "tags"):
        raise HTTPException(400, "detail must be items or tags.")
    start, end, rows = _range_rows(start, end)
    s = build_summary(rows, start, end)
    buf = io.StringIO()
    w = csv.writer(buf)
    if detail == "items":
        w.writerow(["Date", "Kind", "Bullet", "Main tag", "All tags", "Minutes", "Hours"])
        for day, info in s["days"].items():
            for i in info["items"]:
                kind = "to-do (finished)" if i["kind"] == "todo" else i["kind"]
                w.writerow([day, kind, _csv_cell(i["text"].replace("\n", " ")), main_tag(i), " ".join(i["tags"]),
                            i["minutes"] or "", round((i["minutes"] or 0) / 60, 2) if i["minutes"] else ""])
    else:
        w.writerow(["Date", "Main tag", "Minutes", "Hours", "Bullets"])
        for day, info in s["days"].items():
            per: dict[str, list] = {}
            for i in info["items"]:
                acc = per.setdefault(main_tag(i), [0, 0])
                acc[0] += i["minutes"] or 0
                acc[1] += 1
            for tag, (mins, n) in sorted(per.items()):
                w.writerow([day, tag, mins, round(mins / 60, 2), n])
    w.writerow([])
    w.writerow(["Total", "", s["total_minutes"], round(s["total_minutes"] / 60, 2)] if detail == "tags"
               else ["Total", "", "", "", "", s["total_minutes"], round(s["total_minutes"] / 60, 2)])
    return PlainTextResponse("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                             headers={**NO_STORE, "Content-Disposition": f'attachment; filename="timesheet-{start}-to-{end}.csv"'})


@app.get("/search")
def search(query: str = "", tag: str = "", limit: int = 200) -> JSONResponse:
    words = [w for w in query.lower().split() if w][:10]
    tag = tag.lower().lstrip("#").strip()
    if not words and not tag:
        raise HTTPException(400, "Type a word or pick a tag.")
    if len(query) > 200 or len(tag) > 40:
        raise HTTPException(400, "Search text is too long.")
    limit = max(1, min(limit, 200))
    sql = f"SELECT {COLS} FROM items WHERE deleted_at IS NULL"
    params: list = []
    for w in words:
        sql += " AND LOWER(text) LIKE ?"
        params.append("%" + w.replace("\\", "").replace("%", "").replace("_", "") + "%")
    if tag:
        sql += " AND tags LIKE ?"
        params.append(f"% {tag} %")
    sql += " ORDER BY day DESC, position LIMIT ?"
    params.append(limit)
    with _store().connect() as con:
        items = [_public(r) for r in con.execute(sql, params)]
    return JSONResponse({"query": query, "tag": tag, "items": items, "truncated": len(items) == limit}, headers=NO_STORE)


@app.get("/tags")
def tags() -> JSONResponse:
    counts: dict[str, int] = {}
    with _store().connect() as con:
        for r in con.execute("SELECT tags FROM items WHERE deleted_at IS NULL AND tags <> ''"):
            for t in r["tags"].split():
                counts[t] = counts.get(t, 0) + 1
    return JSONResponse({"tags": [{"tag": t, "count": n} for t, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]},
                        headers=NO_STORE)


def _fmt_minutes(m: int) -> str:
    h, mm = divmod(m, 60)
    return f"{h}h {mm:02d}m" if h else f"{mm}m"


@app.get("/export")
def export(format: str = "md"):
    with _store().connect() as con:
        items = [_public(r) for r in con.execute(f"SELECT {COLS} FROM items WHERE deleted_at IS NULL ORDER BY day, position")]
    stamp = date.today().isoformat()
    if format == "json":
        with _store().connect() as con:
            extra = {"templates": [dict(r) for r in con.execute("SELECT * FROM templates ORDER BY name")],
                     "recurring": [dict(r) for r in con.execute("SELECT * FROM recurring ORDER BY created_at")],
                     "settings": _settings(con)}
        return JSONResponse({"exported_at": _iso(_now()), "items": items, **extra},
                            headers={**NO_STORE, "Content-Disposition": f'attachment; filename="work-notes-{stamp}.json"'})
    if format != "md":
        raise HTTPException(400, "format must be md or json.")
    lines = ["# Work Notes", ""]
    last = None
    for i in items:
        if i["day"] != last:
            lines += ["", f"## {i['day']}", ""]
            last = i["day"]
        box = {"done": "- ✅", "note": "- 📝", "todo": "- [x]" if i["checked"] else "- [ ]"}[i["kind"]]
        extra = f" ({_fmt_minutes(i['minutes'])})" if i["minutes"] else ""
        if i["priority"]:
            extra += f" [{PRIORITIES[i['priority']]}]"
        if i["due"]:
            extra += f" (due {i['due']})"
        if i["kind"] == "todo" and i["checked"] and i["checked_on"] and i["checked_on"] != i["day"]:
            extra += f" — finished {i['checked_on']}"
        lines.append(f"{box} {i['text']}{extra}")
    return PlainTextResponse("\n".join(lines).strip() + "\n", media_type="text/markdown; charset=utf-8",
                             headers={**NO_STORE, "Content-Disposition": f'attachment; filename="work-notes-{stamp}.md"'})


# ---------------------------------------------------------------- writes (header required)
@app.post("/items")
async def create_item(request: Request) -> JSONResponse:
    _guard(request)
    data = await _json(request)
    day = check_day(data.get("day"))
    kind = check_kind(data.get("kind", "done"))
    text = check_text(data.get("text"))
    minutes = check_minutes(data.get("minutes"))
    due, priority = check_due(data.get("due")), check_priority(data.get("priority"))
    if kind != "todo":
        due = priority = None
    with _store().connect() as con:
        item_id = _insert(con, day=day, kind=kind, text=text, minutes=minutes, due=due, priority=priority)
        item = _public(_get(con, item_id))
    return JSONResponse(item, status_code=201, headers=NO_STORE)


def _insert(con, *, day: str, kind: str, text: str, minutes: Optional[int] = None, due: Optional[str] = None,
            priority: Optional[int] = None, recurring_id: Optional[str] = None) -> str:
    now = _iso(_now())
    item_id = uuid.uuid4().hex
    con.execute(f"INSERT INTO items ({COLS}) VALUES (?, ?, ?, ?, ?, ?, 0, NULL, NULL, ?, ?, ?, ?, ?, ?)",
                (item_id, day, kind, text, minutes, tags_of(text), _next_position(con, day), now, now, due, priority, recurring_id))
    return item_id


PATCH_FIELDS = {"text", "kind", "minutes", "day", "checked", "checked_on", "due", "priority"}


@app.patch("/items/{item_id}")
async def update_item(item_id: str, request: Request) -> JSONResponse:
    _guard(request)
    data = await _json(request)
    unknown = set(data) - PATCH_FIELDS
    if unknown:
        raise HTTPException(400, f"Unknown field(s): {', '.join(sorted(unknown))}.")
    with _store().connect() as con:
        row = _get(con, item_id)
        sets: dict = {}
        if "text" in data:
            sets["text"] = check_text(data["text"])
            sets["tags"] = tags_of(sets["text"])
        if "kind" in data:
            sets["kind"] = check_kind(data["kind"])
            if sets["kind"] != "todo":
                sets["checked"], sets["checked_on"], sets["due"], sets["priority"] = 0, None, None, None
        if "minutes" in data:
            sets["minutes"] = check_minutes(data["minutes"])
        for field, check in (("due", check_due), ("priority", check_priority)):
            if field in data:
                value = check(data[field])
                if value is not None and (sets.get("kind") or row["kind"]) != "todo":
                    raise HTTPException(400, f"Only a to-do can have a {field}.")
                sets[field] = value
        if "day" in data:
            sets["day"] = check_day(data["day"])
            if sets["day"] != row["day"]:
                sets["position"] = _next_position(con, sets["day"])
        if "checked" in data:
            if (sets.get("kind") or row["kind"]) != "todo":
                raise HTTPException(400, "Only a to-do can be ticked.")
            if not isinstance(data["checked"], bool):
                raise HTTPException(400, "checked must be true or false.")
            sets["checked"] = int(data["checked"])
            sets["checked_on"] = check_day(data.get("checked_on"), "checked_on") if data["checked"] else None
        if not sets:
            return JSONResponse(_public(row), headers=NO_STORE)
        sets["updated_at"] = _iso(_now())
        con.execute(f"UPDATE items SET {', '.join(k + ' = ?' for k in sets)} WHERE id = ?", (*sets.values(), item_id))
        item = _public(_get(con, item_id))
    return JSONResponse(item, headers=NO_STORE)


@app.post("/items/{item_id}/move")
async def move_item(item_id: str, request: Request) -> JSONResponse:
    _guard(request)
    data = await _json(request)
    if data.get("dir") not in ("up", "down"):
        raise HTTPException(400, 'dir must be "up" or "down".')
    with _store().connect() as con:
        row = _get(con, item_id)
        op, order = ("<", "DESC") if data["dir"] == "up" else (">", "ASC")
        other = con.execute(f"SELECT id, position FROM items WHERE deleted_at IS NULL AND day = ? AND position {op} ? "
                            f"ORDER BY position {order} LIMIT 1", (row["day"], row["position"])).fetchone()
        if other:
            con.execute("UPDATE items SET position = ? WHERE id = ?", (other["position"], row["id"]))
            con.execute("UPDATE items SET position = ? WHERE id = ?", (row["position"], other["id"]))
    return JSONResponse({"ok": True, "moved": bool(other)}, headers=NO_STORE)


@app.post("/items/{item_id}/timer")
async def timer(item_id: str, request: Request) -> JSONResponse:
    _guard(request)
    data = await _json(request)
    action = data.get("action")
    if action not in ("start", "stop"):
        raise HTTPException(400, 'action must be "start" or "stop".')
    now = _now()
    stopped = []
    with _store().connect() as con:
        row = _get(con, item_id)
        if action == "start":
            for other in con.execute(f"SELECT {COLS} FROM items WHERE timer_started IS NOT NULL AND id <> ?", (item_id,)).fetchall():
                _stop_timer(con, other, now)
                stopped.append(other["id"])
            if not row["timer_started"]:
                con.execute("UPDATE items SET timer_started = ?, updated_at = ? WHERE id = ?", (_iso(now), _iso(now), item_id))
        elif row["timer_started"]:
            _stop_timer(con, row, now)
        item = _public(_get(con, item_id))
    return JSONResponse({"item": item, "stopped": stopped}, headers=NO_STORE)


@app.delete("/items/{item_id}")
def delete_item(item_id: str, request: Request) -> JSONResponse:
    _guard(request)
    now = _now()
    with _store().connect() as con:
        _get(con, item_id)
        con.execute("UPDATE items SET deleted_at = ?, timer_started = NULL WHERE id = ?", (_iso(now), item_id))
        con.execute("DELETE FROM items WHERE deleted_at IS NOT NULL AND deleted_at < ?", (_iso(now - PURGE_AFTER),))
    return JSONResponse({"ok": True}, headers=NO_STORE)


@app.post("/items/{item_id}/restore")
def restore_item(item_id: str, request: Request) -> JSONResponse:
    _guard(request)
    with _store().connect() as con:
        if not con.execute("UPDATE items SET deleted_at = NULL WHERE id = ? AND deleted_at IS NOT NULL", (item_id,)).rowcount:
            raise HTTPException(404, "Nothing to restore.")
        item = _public(_get(con, item_id))
    return JSONResponse(item, headers=NO_STORE)


# ---------------------------------------------------------------- settings (one owner → one JSON row)
def _settings(con) -> dict:
    row = con.execute("SELECT value FROM settings WHERE key = 'settings'").fetchone()
    out = dict(DEFAULT_SETTINGS)
    if row:
        try:
            out.update({k: v for k, v in json.loads(row["value"]).items() if k in DEFAULT_SETTINGS})
        except ValueError:
            pass
    return out


def check_settings(data: dict) -> dict:
    unknown = set(data) - set(DEFAULT_SETTINGS)
    if unknown:
        raise HTTPException(400, f"Unknown setting(s): {', '.join(sorted(unknown))}.")
    url = data.get("ticket_url", "")
    if not isinstance(url, str) or len(url) > 300:
        raise HTTPException(400, "The ticket link must be text (at most 300 characters).")
    url = url.strip()
    if url and (not re.match(r"^https?://[^\s]+$", url) or "{key}" not in url):
        raise HTTPException(400, "The ticket link must start with https:// and contain {key}, e.g. https://you.atlassian.net/browse/{key}")
    t = data.get("reminder_time", DEFAULT_SETTINGS["reminder_time"])
    if not isinstance(t, str) or not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", t):
        raise HTTPException(400, "Reminder time must look like 17:30.")
    flags = {}
    for k in ("reminder_on", "reminder_weekdays_only"):
        v = data.get(k, DEFAULT_SETTINGS[k])
        if not isinstance(v, bool):
            raise HTTPException(400, f"{k} must be true or false.")
        flags[k] = v
    return {"ticket_url": url, "reminder_time": t, **flags}


@app.get("/settings")
def get_settings() -> JSONResponse:
    with _store().connect() as con:
        return JSONResponse(_settings(con), headers=NO_STORE)


@app.put("/settings")
async def put_settings(request: Request) -> JSONResponse:
    _guard(request)
    with _store().connect() as con:
        merged = check_settings({**_settings(con), **await _json(request)})
        value = json.dumps(merged)
        if con.execute("UPDATE settings SET value = ? WHERE key = 'settings'", (value,)).rowcount == 0:
            con.execute("INSERT INTO settings (key, value) VALUES ('settings', ?)", (value,))
    return JSONResponse(merged, headers=NO_STORE)


# ---------------------------------------------------------------- templates
def check_template(data: dict) -> tuple[str, str]:
    name, body = data.get("name"), data.get("body")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 60:
        raise HTTPException(400, "Give the template a name (at most 60 characters).")
    if not isinstance(body, str) or not template_lines(body):
        raise HTTPException(400, "Write at least one line in the template.")
    if len(template_lines(body)) > MAX_TEMPLATE_LINES:
        raise HTTPException(400, f"A template can have at most {MAX_TEMPLATE_LINES} lines.")
    for _, text in template_lines(body):
        check_text(text)
    return name.strip(), body.strip()


def template_lines(body: str) -> list[tuple[str, str]]:
    """'[ ] Send report' → to-do · 'note: Agenda' → note · anything else → done. A leading '- ' / '* ' / '1. ' is dropped."""
    out = []
    for line in body.splitlines():
        line = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", line).strip()
        if not line:
            continue
        m = re.match(r"^\[\s?\]\s*(.+)$", line)
        if m:
            out.append(("todo", m.group(1).strip()))
        elif line.lower().startswith("note:"):
            if line[5:].strip():
                out.append(("note", line[5:].strip()))
        else:
            out.append(("done", line))
    return out


@app.get("/templates")
def list_templates() -> JSONResponse:
    with _store().connect() as con:
        rows = [dict(r) for r in con.execute("SELECT id, name, body, updated_at FROM templates ORDER BY LOWER(name)")]
    return JSONResponse({"templates": rows}, headers=NO_STORE)


@app.post("/templates")
async def create_template(request: Request) -> JSONResponse:
    _guard(request)
    name, body = check_template(await _json(request))
    now, tid = _iso(_now()), uuid.uuid4().hex
    with _store().connect() as con:
        if con.execute("SELECT COUNT(*) AS n FROM templates").fetchone()["n"] >= MAX_TEMPLATES:
            raise HTTPException(400, f"At most {MAX_TEMPLATES} templates.")
        con.execute("INSERT INTO templates (id, name, body, created_at, updated_at) VALUES (?, ?, ?, ?, ?)", (tid, name, body, now, now))
    return JSONResponse({"id": tid, "name": name, "body": body, "updated_at": now}, status_code=201, headers=NO_STORE)


@app.put("/templates/{tid}")
async def update_template(tid: str, request: Request) -> JSONResponse:
    _guard(request)
    name, body = check_template(await _json(request))
    now = _iso(_now())
    with _store().connect() as con:
        if not con.execute("UPDATE templates SET name = ?, body = ?, updated_at = ? WHERE id = ?", (name, body, now, tid)).rowcount:
            raise HTTPException(404, "That template no longer exists.")
    return JSONResponse({"id": tid, "name": name, "body": body, "updated_at": now}, headers=NO_STORE)


@app.delete("/templates/{tid}")
def delete_template(tid: str, request: Request) -> JSONResponse:
    _guard(request)
    with _store().connect() as con:
        if not con.execute("DELETE FROM templates WHERE id = ?", (tid,)).rowcount:
            raise HTTPException(404, "That template no longer exists.")
    return JSONResponse({"ok": True}, headers=NO_STORE)


@app.post("/templates/{tid}/apply")
async def apply_template(tid: str, request: Request) -> JSONResponse:
    _guard(request)
    day = check_day((await _json(request)).get("day"))
    with _store().connect() as con:
        row = con.execute("SELECT body FROM templates WHERE id = ?", (tid,)).fetchone()
        if not row:
            raise HTTPException(404, "That template no longer exists.")
        ids = [_insert(con, day=day, kind=kind, text=text) for kind, text in template_lines(row["body"])]
    return JSONResponse({"ok": True, "added": len(ids), "ids": ids}, headers=NO_STORE)


# ---------------------------------------------------------------- repeating to-dos
def check_rule(rule: object, days: object) -> str:
    """Returns the stored `days` text: weekly '0,3' (Monday = 0), monthly '15', otherwise ''."""
    if rule not in RULES:
        raise HTTPException(400, f"Repeat must be one of {', '.join(RULES)}.")
    if rule == "weekly":
        if not isinstance(days, list) or not days or any(isinstance(d, bool) or d not in range(7) for d in days):
            raise HTTPException(400, "Pick at least one weekday.")
        return ",".join(str(d) for d in sorted(set(days)))
    if rule == "monthly":
        if isinstance(days, bool) or days not in range(1, 32):
            raise HTTPException(400, "Pick a day of the month (1–31).")
        return str(days)
    return ""


def is_due(rule: str, days: str, d: date) -> bool:
    if rule == "daily":
        return True
    if rule == "weekdays":
        return d.weekday() < 5
    if rule == "weekly":
        return str(d.weekday()) in days.split(",")
    last = (date(d.year + (d.month == 12), d.month % 12 + 1, 1) - timedelta(days=1)).day
    return d.day == min(int(days), last)          # "31st" in a 30-day month = the 30th


def latest_due(rule: str, days: str, after: Optional[str], start: str, today: str) -> Optional[str]:
    """The latest day ≤ today, ≥ start and > after on which the rule is due (looks back at most 62 days)."""
    d, stop = date.fromisoformat(today), max(start, after or "", (date.fromisoformat(today) - timedelta(days=62)).isoformat())
    while d.isoformat() >= stop:
        if d.isoformat() != after and is_due(rule, days, d):
            return d.isoformat()
        d -= timedelta(days=1)
    return None


def _rule_public(r: dict) -> dict:
    out = dict(r)
    out["active"] = bool(r["active"])
    out["days"] = [int(x) for x in r["days"].split(",")] if r["rule"] == "weekly" else (int(r["days"]) if r["rule"] == "monthly" else None)
    return out


@app.get("/recurring")
def list_recurring() -> JSONResponse:
    with _store().connect() as con:
        rows = [_rule_public(r) for r in con.execute("SELECT * FROM recurring ORDER BY created_at")]
    return JSONResponse({"rules": rows}, headers=NO_STORE)


@app.post("/recurring")
async def create_recurring(request: Request) -> JSONResponse:
    _guard(request)
    data = await _json(request)
    text, start = check_text(data.get("text")), check_day(data.get("start_day"), "start_day")
    rule = data.get("rule")
    days = check_rule(rule, data.get("days"))
    priority, now, rid = check_priority(data.get("priority")), _iso(_now()), uuid.uuid4().hex
    with _store().connect() as con:
        if con.execute("SELECT COUNT(*) AS n FROM recurring").fetchone()["n"] >= MAX_RECURRING:
            raise HTTPException(400, f"At most {MAX_RECURRING} repeating to-dos.")
        con.execute("INSERT INTO recurring (id, text, rule, days, priority, start_day, last_day, active, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, NULL, 1, ?, ?)", (rid, text, rule, days, priority, start, now, now))
        row = con.execute("SELECT * FROM recurring WHERE id = ?", (rid,)).fetchone()
    return JSONResponse(_rule_public(row), status_code=201, headers=NO_STORE)


@app.patch("/recurring/{rid}")
async def update_recurring(rid: str, request: Request) -> JSONResponse:
    _guard(request)
    data = await _json(request)
    unknown = set(data) - {"text", "rule", "days", "priority", "active"}
    if unknown:
        raise HTTPException(400, f"Unknown field(s): {', '.join(sorted(unknown))}.")
    with _store().connect() as con:
        row = con.execute("SELECT * FROM recurring WHERE id = ?", (rid,)).fetchone()
        if not row:
            raise HTTPException(404, "That repeating to-do no longer exists.")
        sets: dict = {}
        if "text" in data:
            sets["text"] = check_text(data["text"])
        if "rule" in data or "days" in data:
            sets["rule"] = data.get("rule", row["rule"])
            sets["days"] = check_rule(sets["rule"], data.get("days"))
        if "priority" in data:
            sets["priority"] = check_priority(data["priority"])
        if "active" in data:
            if not isinstance(data["active"], bool):
                raise HTTPException(400, "active must be true or false.")
            sets["active"] = int(data["active"])
        if sets:
            sets["updated_at"] = _iso(_now())
            con.execute(f"UPDATE recurring SET {', '.join(k + ' = ?' for k in sets)} WHERE id = ?", (*sets.values(), rid))
        row = con.execute("SELECT * FROM recurring WHERE id = ?", (rid,)).fetchone()
    return JSONResponse(_rule_public(row), headers=NO_STORE)


@app.delete("/recurring/{rid}")
def delete_recurring(rid: str, request: Request) -> JSONResponse:
    """Removes the RULE only; to-dos it already made stay."""
    _guard(request)
    with _store().connect() as con:
        if not con.execute("DELETE FROM recurring WHERE id = ?", (rid,)).rowcount:
            raise HTTPException(404, "That repeating to-do no longer exists.")
    return JSONResponse({"ok": True}, headers=NO_STORE)


@app.post("/recurring/run")
async def run_recurring(request: Request) -> JSONResponse:
    """The page calls this when it opens (and when the date changes) with the browser's today."""
    _guard(request)
    today = check_day((await _json(request)).get("today"), "today")
    created = []
    with _store().connect() as con:
        for r in con.execute("SELECT * FROM recurring WHERE active = 1 ORDER BY created_at").fetchall():
            due = latest_due(r["rule"], r["days"], r["last_day"], r["start_day"], today)
            if not due:
                continue
            # claim this occurrence: only one tab / process wins (the WHERE re-checks last_day after any row lock)
            if not con.execute("UPDATE recurring SET last_day = ? WHERE id = ? AND COALESCE(last_day, '') = ?",
                               (due, r["id"], r["last_day"] or "")).rowcount:
                continue
            still_open = con.execute("SELECT 1 FROM items WHERE recurring_id = ? AND kind = 'todo' AND checked = 0 "
                                     "AND deleted_at IS NULL", (r["id"],)).fetchone()
            if still_open:
                continue                          # the open one stands for this occurrence too: nothing piles up
            created.append(_insert(con, day=due, kind="todo", text=r["text"], due=due, priority=r["priority"], recurring_id=r["id"]))
    return JSONResponse({"ok": True, "created": len(created), "ids": created}, headers=NO_STORE)
