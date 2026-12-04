"""Work Notes (work-notes): bullets saved in a REAL temporary SQLite-backed SqlStore — days, carried to-dos, timers, soft delete, summary, search, guards."""
import importlib.util
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "work-notes"
sys.path.insert(0, str(REPO))
from core.state.sqlstore import SqlStore  # noqa: E402

H = {"X-Work-Notes": "1"}


def _load():
    spec = importlib.util.spec_from_file_location("work_notes_server_t", TOOL / "server.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


srv = _load()


@pytest.fixture
def c(tmp_path, monkeypatch):
    monkeypatch.delenv("TOOLBOX_DATABASE_URL", raising=False)
    monkeypatch.setattr(srv, "STORE", SqlStore("work_notes", sqlite_path=tmp_path / "n.db", ddl=srv._SCHEMA, add_columns=srv._ADD_COLUMNS, backend="sqlite"))
    monkeypatch.setattr(srv, "_ready", False)
    return TestClient(srv.app)


def add(c, day="2026-11-30", text="Fixed login #Acme", kind="done", minutes=None):
    r = c.post("/items", json={"day": day, "kind": kind, "text": text, "minutes": minutes}, headers=H)
    assert r.status_code == 201, r.text
    return r.json()


def test_page_and_health(c):
    r = c.get("/")
    assert r.status_code == 200 and "Work Notes" in r.text
    assert c.get("/health").json() == {"ok": True, "tool": "work-notes"}


def test_page_uses_relative_paths_and_no_innerhtml():
    html = (TOOL / "ui" / "index.html").read_text()
    assert "fetch(\"/" not in html and "fetch('/" not in html and "fetch(`/" not in html
    assert "innerHTML" not in html.split("<script>", 1)[1]


def test_writes_need_the_header(c):
    i = add(c)
    assert c.post("/items", json={"day": "2026-11-30", "text": "x"}).status_code == 403
    assert c.patch(f"/items/{i['id']}", json={"text": "y"}).status_code == 403
    assert c.delete(f"/items/{i['id']}").status_code == 403
    assert c.post(f"/items/{i['id']}/timer", json={"action": "start"}).status_code == 403
    assert c.post(f"/items/{i['id']}/restore").status_code == 403
    assert c.post(f"/items/{i['id']}/move", json={"dir": "up"}).status_code == 403


def test_validation(c):
    bad = [{"day": "2026-13-01", "text": "x"}, {"day": "30-11-2026", "text": "x"}, {"day": "2026-11-30", "text": "  "},
           {"day": "2026-11-30", "text": "x", "kind": "idea"}, {"day": "2026-11-30", "text": "x", "minutes": -1},
           {"day": "2026-11-30", "text": "x", "minutes": 2000}, {"day": "2026-11-30", "text": "x", "minutes": "1h"},
           {"day": "2026-11-30", "text": "x" * 2001}]
    for body in bad:
        assert c.post("/items", json=body, headers=H).status_code == 400, body
    i = add(c)
    assert c.patch(f"/items/{i['id']}", json={"colour": "red"}, headers=H).status_code == 400
    assert c.patch(f"/items/{i['id']}", json={"checked": True, "checked_on": "2026-11-30"}, headers=H).status_code == 400  # not a to-do
    assert c.get("/day/yesterday").status_code == 400


def test_day_tags_minutes_and_order(c):
    a = add(c, text="Fixed login #Acme #db #db", minutes=90)
    b = add(c, text="Standup notes", kind="note", minutes=15)
    add(c, day="2026-11-29", text="Other day")
    d = c.get("/day/2026-11-30").json()
    assert [i["id"] for i in d["items"]] == [a["id"], b["id"]]
    assert d["items"][0]["tags"] == ["acme", "db"]
    assert d["total_minutes"] == 105
    assert c.post(f"/items/{b['id']}/move", json={"dir": "up"}, headers=H).json()["moved"] is True
    assert [i["id"] for i in c.get("/day/2026-11-30").json()["items"]] == [b["id"], a["id"]]
    assert c.post(f"/items/{b['id']}/move", json={"dir": "up"}, headers=H).json()["moved"] is False


def test_todo_carries_over_and_counts_on_the_day_it_is_ticked(c):
    t = add(c, day="2026-11-27", text="Write report #docs", kind="todo", minutes=30)
    d = c.get("/day/2026-11-30").json()
    assert [i["id"] for i in d["carried"]] == [t["id"]] and d["total_minutes"] == 0
    assert c.get("/day/2026-11-26").json()["carried"] == []            # not before it was written
    r = c.patch(f"/items/{t['id']}", json={"checked": True, "checked_on": "2026-11-30"}, headers=H).json()
    assert r["checked"] and r["checked_on"] == "2026-11-30"
    d = c.get("/day/2026-11-30").json()
    assert d["carried"] == [] and [i["id"] for i in d["finished_here"]] == [t["id"]] and d["total_minutes"] == 30
    assert c.get("/day/2026-11-27").json()["total_minutes"] == 0
    s = c.get("/summary?start=2026-11-23&end=2026-11-29").json()
    assert s["total_minutes"] == 0 and s["open_todos"] == []
    s = c.get("/summary?start=2026-11-30&end=2026-12-06").json()
    assert s["total_minutes"] == 30 and s["minutes_by_tag"] == {"docs": 30}
    # unticking clears the day; switching kind away from todo clears the tick
    c.patch(f"/items/{t['id']}", json={"checked": False}, headers=H)
    assert c.get("/day/2026-11-30").json()["carried"][0]["checked_on"] is None


def test_move_to_another_day(c):
    t = add(c, day="2026-11-27", kind="todo", text="Call bank")
    add(c, day="2026-11-30", text="first")
    moved = c.patch(f"/items/{t['id']}", json={"day": "2026-11-30"}, headers=H).json()
    assert moved["day"] == "2026-11-30"
    d = c.get("/day/2026-11-30").json()
    assert d["carried"] == [] and d["items"][-1]["id"] == t["id"]


def test_timer_adds_minutes_and_only_one_runs(c, monkeypatch):
    a, b = add(c, minutes=10), add(c, text="second")
    start = datetime(2026, 11, 30, 9, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(srv, "_now", lambda: start)
    assert c.post(f"/items/{a['id']}/timer", json={"action": "start"}, headers=H).json()["item"]["timer_started"]
    monkeypatch.setattr(srv, "_now", lambda: start + timedelta(minutes=25, seconds=10))
    r = c.post(f"/items/{b['id']}/timer", json={"action": "start"}, headers=H).json()
    assert r["stopped"] == [a["id"]]
    items = {i["id"]: i for i in c.get("/day/2026-11-30").json()["items"]}
    assert items[a["id"]]["minutes"] == 10 + 26 and items[a["id"]]["timer_started"] is None   # partial minute rounds up
    monkeypatch.setattr(srv, "_now", lambda: start + timedelta(minutes=26))
    assert c.post(f"/items/{b['id']}/timer", json={"action": "stop"}, headers=H).json()["item"]["minutes"] == 1


def test_soft_delete_restore_and_purge(c, monkeypatch):
    a = add(c)
    assert c.delete(f"/items/{a['id']}", headers=H).json()["ok"]
    assert c.get("/day/2026-11-30").json()["items"] == []
    assert c.patch(f"/items/{a['id']}", json={"text": "x"}, headers=H).status_code == 404
    assert c.post(f"/items/{a['id']}/restore", headers=H).json()["id"] == a["id"]
    assert c.post(f"/items/{a['id']}/restore", headers=H).status_code == 404
    # deleted more than 30 days ago → gone for good on the next delete
    c.delete(f"/items/{a['id']}", headers=H)
    b = add(c, text="later")
    monkeypatch.setattr(srv, "_now", lambda: datetime.now(timezone.utc) + timedelta(days=31))
    c.delete(f"/items/{b['id']}", headers=H)
    assert c.post(f"/items/{a['id']}/restore", headers=H).status_code == 404
    assert c.post(f"/items/{b['id']}/restore", headers=H).status_code == 200


def test_summary_calendar_search_tags_export(c):
    add(c, day="2026-11-30", text="Fixed login #acme", minutes=60)
    add(c, day="2026-12-01", text="Deploy #acme #ops", minutes=30)
    add(c, day="2026-12-01", text="Lunch chat", kind="note")
    add(c, day="2026-12-02", text="Plan sprint", kind="todo")
    s = c.get("/summary?start=2026-11-30&end=2026-12-06").json()
    assert len(s["days"]) == 7 and s["total_minutes"] == 90 and s["done_count"] == 2
    assert s["minutes_by_tag"] == {"acme": 90, "(no tag)": 0}          # time counts under the FIRST tag only
    assert [i["text"] for i in s["open_todos"]] == ["Plan sprint"]
    assert c.get("/summary?start=2026-12-06&end=2026-11-30").status_code == 400
    assert c.get("/summary?start=2026-01-01&end=2027-12-31").status_code == 400
    assert c.get("/summary").status_code == 200                       # default: this week (AI action)
    cal = c.get("/calendar?month=2026-12").json()["days"]
    assert cal["2026-12-01"] == {"count": 2, "minutes": 30, "open": 0} and cal["2026-12-02"]["open"] == 1 and "2026-11-30" not in cal
    assert [i["text"] for i in c.get("/search?query=LOGIN").json()["items"]] == ["Fixed login #acme"]
    assert [i["day"] for i in c.get("/search?tag=%23acme").json()["items"]] == ["2026-12-01", "2026-11-30"]
    assert c.get("/search?tag=trial").json()["items"] == []            # whole tags only
    assert c.get("/search?query=100%25").json()["items"] == []             # LIKE wildcards are not special
    assert c.get("/search").status_code == 400
    assert c.get("/tags").json()["tags"][0] == {"tag": "acme", "count": 2}
    md = c.get("/export?format=md")
    assert "## 2026-12-01" in md.text and "- ✅ Deploy #acme #ops (30m)" in md.text and "- [ ] Plan sprint" in md.text
    assert len(c.get("/export?format=json").json()["items"]) == 4


def test_manifest_ai_actions_are_get_routes():
    import yaml
    m = yaml.safe_load((TOOL / "manifest.yaml").read_text())
    routes = {r.path.lstrip("/") for r in srv.app.routes if "GET" in getattr(r, "methods", set())}
    assert m["state"] == ["durable"] and m["runtime"] == "data"
    for a in m["ai"]["actions"]:
        assert a["path"] in routes, a["path"]


def test_due_and_priority_only_on_todos_and_sorting(c):
    a = add(c, day="2026-11-20", kind="todo", text="low one")
    c.patch(f"/items/{a['id']}", json={"priority": 3}, headers=H)
    b = c.post("/items", json={"day": "2026-11-25", "kind": "todo", "text": "urgent", "priority": 1, "due": "2026-12-01"}, headers=H).json()
    assert b["priority"] == 1 and b["due"] == "2026-12-01"
    n = c.post("/items", json={"day": "2026-11-25", "kind": "done", "text": "x", "priority": 1, "due": "2026-12-01"}, headers=H).json()
    assert n["priority"] is None and n["due"] is None                    # silently dropped on create for non-to-dos
    assert c.patch(f"/items/{n['id']}", json={"priority": 1}, headers=H).status_code == 400
    assert c.patch(f"/items/{a['id']}", json={"priority": 5}, headers=H).status_code == 400
    assert c.patch(f"/items/{a['id']}", json={"due": "soon"}, headers=H).status_code == 400
    assert [i["text"] for i in c.get("/day/2026-11-30").json()["carried"]] == ["urgent", "low one"]
    # switching away from to-do clears due + priority
    assert c.patch(f"/items/{b['id']}", json={"kind": "done"}, headers=H).json()["priority"] is None


def test_timesheet_csv(c):
    add(c, day="2026-11-30", text="=cmd|evil #client-a #ops", minutes=90)
    add(c, day="2026-11-30", text="Untagged", minutes=30)
    add(c, day="2026-12-01", text="More #client-a", minutes=45)
    r = c.get("/timesheet?start=2026-11-30&end=2026-12-06")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    body = r.text.lstrip("\ufeff")
    assert "'=cmd|evil" in body and "\n=cmd" not in body                 # no Excel formulas
    assert "Total,,,,,165,2.75" in body
    t = c.get("/timesheet?start=2026-11-30&end=2026-12-06&detail=tags").text
    assert "2026-11-30,client-a,90,1.5,1" in t and "2026-11-30,(no tag),30,0.5,1" in t and "Total,,165,2.75" in t
    assert c.get("/timesheet?start=2026-11-30&end=2026-12-06&detail=x").status_code == 400


def test_settings(c):
    assert c.get("/settings").json() == srv.DEFAULT_SETTINGS
    assert c.put("/settings", json={"ticket_url": "x"}).status_code == 403
    for bad in [{"ticket_url": "javascript:alert(1)//{key}"}, {"ticket_url": "https://x/browse/"}, {"reminder_time": "25:00"},
                {"reminder_on": "yes"}, {"colour": 1}]:
        assert c.put("/settings", json=bad, headers=H).status_code == 400, bad
    r = c.put("/settings", json={"ticket_url": "https://acme.atlassian.net/browse/{key}", "reminder_on": True}, headers=H).json()
    assert r["reminder_on"] and r["reminder_time"] == "17:30"
    assert c.put("/settings", json={"reminder_time": "18:05"}, headers=H).json()["ticket_url"].endswith("{key}")   # merge, not replace


def test_templates(c):
    body = "note: Standup\n- [ ] Check emails\n[] Review PRs #code\nWrote notes\n\n  "
    t = c.post("/templates", json={"name": "Daily", "body": body}, headers=H).json()
    assert c.post("/templates", json={"name": "", "body": "x"}, headers=H).status_code == 400
    assert c.post("/templates", json={"name": "Empty", "body": "\n \n"}, headers=H).status_code == 400
    r = c.post(f"/templates/{t['id']}/apply", json={"day": "2026-11-30"}, headers=H).json()
    assert r["added"] == 4
    items = c.get("/day/2026-11-30").json()["items"]
    assert [(i["kind"], i["text"]) for i in items] == [("note", "Standup"), ("todo", "Check emails"), ("todo", "Review PRs #code"), ("done", "Wrote notes")]
    c.put(f"/templates/{t['id']}", json={"name": "Renamed", "body": "x"}, headers=H)
    assert c.get("/templates").json()["templates"][0]["name"] == "Renamed"
    assert c.delete(f"/templates/{t['id']}", headers=H).json()["ok"]
    assert c.post(f"/templates/{t['id']}/apply", json={"day": "2026-11-30"}, headers=H).status_code == 404


def test_rule_dates():
    assert srv.is_due("weekdays", "", srv.date(2026, 11, 30)) and not srv.is_due("weekdays", "", srv.date(2026, 11, 29))
    assert srv.is_due("weekly", "0,4", srv.date(2026, 12, 4)) and not srv.is_due("weekly", "0,4", srv.date(2026, 12, 3))
    assert srv.is_due("monthly", "31", srv.date(2026, 11, 30)) and srv.is_due("monthly", "31", srv.date(2026, 12, 31))
    assert srv.latest_due("weekly", "0", None, "2026-11-01", "2026-12-03") == "2026-11-30"
    assert srv.latest_due("weekly", "0", "2026-11-30", "2026-11-01", "2026-12-03") is None
    assert srv.latest_due("daily", "", None, "2026-12-04", "2026-12-03") is None     # not before the rule started


def test_recurring_makes_one_and_never_piles_up(c):
    bad = [{"text": "x", "rule": "hourly", "start_day": "2026-11-30"}, {"text": "x", "rule": "weekly", "days": [], "start_day": "2026-11-30"},
           {"text": "x", "rule": "monthly", "days": 0, "start_day": "2026-11-30"}, {"text": "", "rule": "daily", "start_day": "2026-11-30"}]
    for b in bad:
        assert c.post("/recurring", json=b, headers=H).status_code == 400, b
    rule = c.post("/recurring", json={"text": "Send report #reports", "rule": "weekly", "days": [0], "priority": 2, "start_day": "2026-11-30"}, headers=H).json()
    run = lambda day: c.post("/recurring/run", json={"today": day}, headers=H).json()["created"]
    assert run("2026-11-30") == 1 and run("2026-11-30") == 0             # Monday: one; running again: none
    first = c.get("/day/2026-11-30").json()["items"][0]
    assert first["kind"] == "todo" and first["due"] == "2026-11-30" and first["priority"] == 2 and first["recurring_id"] == rule["id"]
    assert run("2026-12-08") == 0                                         # next Monday: last one still open → no pile-up
    assert run("2026-12-14") == 0
    c.patch(f"/items/{first['id']}", json={"checked": True, "checked_on": "2026-12-15"}, headers=H)
    assert run("2026-12-15") == 0                                         # Mon 14 was absorbed by the open one
    assert run("2026-12-21") == 1                                         # the following Monday: a fresh one
    c.patch(f"/recurring/{rule['id']}", json={"active": False}, headers=H)
    for it in c.get("/day/2026-12-21").json()["items"]:
        c.patch(f"/items/{it['id']}", json={"checked": True, "checked_on": "2026-12-21"}, headers=H)
    assert run("2026-12-28") == 0                                         # paused
    assert c.get("/recurring").json()["rules"][0]["days"] == [0]
    assert c.delete(f"/recurring/{rule['id']}", headers=H).json()["ok"]
    assert len(c.get("/search?tag=reports").json()["items"]) == 2         # made to-dos stay


def test_export_json_is_a_full_backup(c):
    add(c)
    c.post("/templates", json={"name": "T", "body": "x"}, headers=H)
    c.post("/recurring", json={"text": "r", "rule": "daily", "start_day": "2026-11-30"}, headers=H)
    d = c.get("/export?format=json").json()
    assert len(d["items"]) == 1 and len(d["templates"]) == 1 and len(d["recurring"]) == 1 and "ticket_url" in d["settings"]
