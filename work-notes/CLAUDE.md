# Work Notes (`work-notes/`, package `work_notes`) — tool-local notes

<!-- O3-pointer -->
> **Start here:** repo rules `../CLAUDE.md` (hard rules + task→file table) · where things live in this tool: `./KNOWLEDGE_MAP.md` · what was done last / what is left: `../docs/roadmap/ROADMAP.md` Handoff log. Do not change anything outside this tool's folder unless the task says so.

Created 2026-11-30 from `tools/_template` (owner asked: "a tool for taking notes — date, bullet points, store notes, work tracker of what I did, optional time; suggest more features").

## What it is
The owner's daily work log (single user — no accounts, no sharing). One **bullet** belongs to one **day** and is one of three kinds: ✅ **done** (work done, the default), ☐ **to-do**
(stays visible as "Still open from earlier days" on every later day until ticked; may have a **due date** and **priority** 1 high / 2 medium / 3 low), 📝 **note**.
Any bullet may have an optional **time** (typed `45m`, `1h 30m`, `1.5h`, `1:30`, `90`) and **#tags**. Also: ▶ timer (one at a time), month calendar, Week view
(time per day / per first tag, open to-dos, Copy week, **timesheet CSV**), Copy standup, Search + tag cloud, soft delete with Undo, Markdown / JSON export (JSON = full backup).
**⚙ Settings** (a `<dialog>`; `#settings` opens it): 🔁 **repeating to-dos**, 📄 **templates** (applied from the "Add a template…" list on the Day page),
🔗 **ticket links** (`ABC-123` → the owner's URL pattern with `{key}`; https:// links always clickable), ⏰ **end-of-day reminder** (browser notification + banner).
It deliberately does NOT do: rich text / images, sharing, sync to other apps, reminders when no Work Notes tab is open.

## Where things live
| Concern | File |
|---|---|
| Endpoints, validation, tag parsing, summary maths, timers, soft delete + purge, settings, templates, repeating rules, timesheet | `server.py` (docstring lists every endpoint) |
| The page (Day / Week / Search tabs, settings dialog, time parsing, standup + week text, reminder loop) | `ui/index.html` |
| Mounting, `state: [durable]`, the 3 read-only AI actions | `manifest.yaml` |
| Unit tests (real temporary SQLite SqlStore) | `../tests/unit/test_work_notes.py` |
| Smoke tests (live, read-only) | `../tests/smoke/test_work_notes.py` |

## Rules for this tool
- Data = Postgres schema `work_notes`: `items`, `recurring`, `templates`, `settings` (one JSON row), via `SqlStore` (SQLite file `data/work-notes/notes.db` only standalone). Runtime `data` (light has no DB driver).
- **New columns on an existing table go in `_ADD_COLUMNS`** (`ADD COLUMN IF NOT EXISTS`), never into the CREATE TABLE text — the live table already exists (due / priority / recurring_id were added this way).
- **Every write needs the header `X-Work-Notes: 1`** (blocks other websites; tested). Reads are plain GETs so the AI actions (`work_summary`, `search_work_notes`, `work_day`) can call them — keep them read-only.
- **Days are the browser's local dates**; the container runs in UTC, so the page always sends `day` / `checked_on` / `today` / `start_day`. Only `GET /summary` / `/timesheet` without arguments use the server's date.
- A ticked to-do counts (time, week view, timesheet) on the day it was **ticked** (`checked_on`) — `effective_day()`.
- **Time per tag counts under a bullet's FIRST #tag only** (`main_tag`) so tag totals add up to the real total (owner timesheets). Week view and CSV use the same rule.
- **Repeating to-dos never pile up:** `/recurring/run` makes ONE to-do on the latest due day ≤ today (looks back ≤ 62 days), and none while the previous one from that rule is still open
  (that occurrence is "absorbed": `last_day` still advances). The claim is `UPDATE … WHERE COALESCE(last_day,'') = old` so two tabs never both create. The page runs it on load and when the date changes.
  Deleting a rule keeps the to-dos it made. Monthly day 31 = the last day of shorter months.
- Due date / priority exist only on to-dos (dropped on create for other kinds, 400 on PATCH, cleared when the kind changes).
- Timesheet CSV: cells starting with `= + - @` get a leading `'` (no Excel formulas); UTF-8 BOM so Excel shows emoji/accents.
- Delete is soft (`deleted_at`, Undo); rows deleted > 30 days ago are purged on the next delete. Templates and rules are hard-deleted (with a confirm in the page).
- User text is rendered with `textContent` / DOM nodes only (a unit test refuses the word innerHTML in the script); links get `rel=noopener noreferrer`; the ticket URL must be http(s) and contain `{key}`.
- The reminder is page-side only: checked every minute while a tab is open, once per day across tabs (`localStorage workNotes.reminded`).

## Gotchas
- AI action input names must be ≥ 2 characters — the search parameter is `query`, not `q` (test_ai_manifest caught it).
- The global `* { margin: 0 }` reset pins a `<dialog>` to the top-left corner — `dialog { margin: auto }` fixes it.
- The host has no fastapi/pytest: run tests in the image, e.g.
  `docker run --rm --user $(id -u):$(id -g) -v $PWD:/repo -w /repo -e HOME=/tmp toolbox-rt-data sh -c 'pip install -q --target /tmp/pt pytest; PYTHONPATH=/tmp/pt python3 -m pytest -q -p no:cacheprovider tests/unit/test_work_notes.py'`.
- Preview without touching the owner's data: `docker run -d --name wn-preview -p 127.0.0.1:8099:8099 -v $PWD/work-notes:/app/work_notes:ro -w /app toolbox-rt-data sh -c 'env -u TOOLBOX_DATABASE_URL uvicorn work_notes.server:app --host 0.0.0.0 --port 8099'` (SQLite inside the container; remove it after).

## History
- 2026-11-30 v1: bullets, time, timer, tags, calendar, week, standup, search, export, AI read actions.
- 2026-11-30 v2 (owner: "yes, used by a single person, you start"): repeating to-dos, templates, due + priority, timesheet CSV, ticket/URL links, end-of-day reminder.
  Not built: idea 7 "Claude adds bullets from chat" — see the Handoff log for the owner's choice.
