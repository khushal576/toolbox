<!-- Repo-wide map: ../KNOWLEDGE_MAP.md · Rules: ./CLAUDE.md -->

## Tool: Work Notes — mounted at `/tools/work-notes/`

| If you need to change... | Go to |
|---|---|
| Table / columns | `server.py` `_SCHEMA` (add columns with `SqlStore(add_columns=…)`, never by editing an existing CREATE) |
| Validation (day, text, minutes, kind), #tag parsing | `server.py` `check_*`, `tags_of`, `TAG_RE` |
| Which day a bullet counts on | `server.py` `effective_day` |
| Day view data (items, carried to-dos, finished here, total) | `server.py` `get_day` |
| Calendar dots | `server.py` `calendar` · page `loadCalendar` |
| Week totals, per-tag minutes, open to-dos (also the AI action) | `server.py` `build_summary` / `summary` · page `loadWeek`, `copyWeekBtn` |
| Search / tags / export | `server.py` `search`, `tags`, `export` · page `runSearch`, `loadTags` |
| Create / edit / tick / move day / reorder | `server.py` `create_item`, `update_item`, `move_item` · page `addItems`, `editRow`, `toggleTodo`, `move` |
| Timer | `server.py` `timer`, `_stop_timer` · page `timer`, `startTick` |
| Delete / Undo / purge | `server.py` `delete_item`, `restore_item`, `PURGE_AFTER` · page `remove`, `toast` |
| Time typing ("1h 30m") | page `parseTime`, `fmt` |
| Due date / priority, open to-do order | `server.py` `check_due`, `check_priority`, `todo_order` · page `itemRow` badges, `editRow`, `#todoExtras` |
| Timesheet CSV, first-tag rule | `server.py` `timesheet`, `main_tag`, `_csv_cell`, `_range_rows` · page `tsGo` |
| Settings (ticket link, reminder) | `server.py` `_settings`, `check_settings` · page `loadSettings`, `fillSettings`, `saveSettings` |
| Ticket / URL links in bullets | page `TOKEN_RE`, `richText` |
| Templates | `server.py` `template_lines`, `*_template` · page `loadTemplates`, `tplPick`, `loadTplList` |
| Repeating to-dos | `server.py` `check_rule`, `is_due`, `latest_due`, `run_recurring` · page `runRecurring`, `loadRules`, `ruleAdd` |
| End-of-day reminder | page `checkReminder`, `remind`, `#banner` |
| New columns on the live table | `server.py` `_ADD_COLUMNS` |
| Standup text | page `standupBtn` handler |
| The page (layout, behaviour) | `ui/index.html` |
| How the tool is listed / mounted, AI actions | `manifest.yaml` |
| Its image / packages | `../Dockerfile` (`COPY work-notes/…`), `../requirements/data.txt` (nothing extra needed) |
| Tests | `../tests/unit/test_work_notes.py`, `../tests/smoke/test_work_notes.py`, the `API_CHECKS` line in `../tests/smoke/test_api.py` |
