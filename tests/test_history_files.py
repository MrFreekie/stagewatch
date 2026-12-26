"""History files: list days, download chosen days, free space, and load a file back in (untrusted input)."""
from __future__ import annotations

import sqlite3
import time
import types

import pytest
from fastapi.testclient import TestClient

from stagewatch.core import history_files as hf
from stagewatch.core.hub import Hub
from stagewatch.web.server import create_app

LIST, DOWN, UP, LOAD, DISCARD = ("/api/admin/history", "/api/admin/history/download", "/api/admin/history/upload",
                                 "/api/admin/history/load", "/api/admin/history/discard")
DEMO = "/api/admin/report/demo"


def make_client(tmp_path, demo=True):
    h = Hub(tmp_path, emulate=True)
    c = TestClient(create_app(h))
    c.__enter__()
    c.hub = h
    assert c.post("/api/admin/setup", json={"pin": "4711"}).status_code == 200
    if demo:
        assert c.post(DEMO).status_code == 200
    return c


@pytest.fixture
def client(tmp_path):
    c = make_client(tmp_path / "a")
    yield c
    c.__exit__(None, None, None)


@pytest.fixture
def other(tmp_path):
    c = make_client(tmp_path / "b", demo=False)
    yield c
    c.__exit__(None, None, None)


def demo_day(client):
    days = client.get(LIST).json()["days"]
    return next(d for d in days if "Day 0 (yesterday)" in d["shows"])


def transfer_files(client):
    d = client.hub.data_dir / hf.TRANSFER_DIR
    return list(d.iterdir()) if d.is_dir() else []


def test_needs_admin_and_same_origin(client):
    anon = TestClient(client.app)
    for url in (LIST, DOWN + "?days=2026-01-01"):
        assert anon.get(url).status_code == 401
    assert anon.post(UP, content=b"x").status_code == 401
    assert anon.post(LOAD + "?token=" + "0" * 32).status_code == 401
    assert client.get(LIST, headers={"origin": "http://evil.example"}).status_code == 403
    assert client.post(UP, content=b"x", headers={"origin": "http://evil.example"}).status_code == 403


def test_list_shows_days_and_disk(client):
    body = client.get(LIST).json()
    day = demo_day(client)
    assert day["readings"] > 0 and day["bytes"] > 0
    disk = body["disk"]
    assert disk["free"] > 0 and disk["total"] >= disk["free"] and disk["history"] > 0
    assert disk["low"] is False and isinstance(disk["low_at"], int)


def test_disk_low_flag_and_days_left(client):
    client.hub._disk_free = lambda p: 100 * 1024 * 1024
    assert client.get(LIST).json()["disk"]["low"] is True
    client.hub._disk_free = lambda p: 50 * 1024 ** 3
    disk = client.get(LIST).json()["disk"]
    assert disk["low"] is False and disk["days_left"] and disk["per_day"]


def test_download_one_day_is_a_history_file(client, tmp_path):
    day = demo_day(client)["day"]
    r = client.get(DOWN, params={"days": day})
    assert r.status_code == 200
    assert r.headers["content-disposition"] == f'attachment; filename="stagewatch-history-{day}.sqlite3"'
    assert r.headers["cache-control"] == "no-store"
    out = tmp_path / "got.sqlite3"
    out.write_bytes(r.content)
    db = sqlite3.connect(out)
    assert db.execute("SELECT value FROM export_info WHERE key = 'app'").fetchone()[0] == hf.APP
    assert db.execute("SELECT COUNT(*) FROM states").fetchone()[0] == demo_day(client)["readings"]
    db.close()
    assert transfer_files(client) == []       # the working file is gone once sent


def test_download_refusals(client):
    assert client.get(DOWN).status_code == 422
    assert client.get(DOWN, params={"days": "yesterday"}).status_code == 422
    assert client.get(DOWN, params={"days": "1999-01-01"}).status_code == 404
    many = ",".join(f"2026-01-{d:02d}" for d in range(1, 29)) + "," + ",".join(f"2026-02-{d:02d}" for d in range(1, 29)) \
        + ",2026-03-01,2026-03-02,2026-03-03,2026-03-04,2026-03-05,2026-03-06,2026-03-07"
    r = client.get(DOWN, params={"days": many})
    assert r.status_code == 422 and "at most" in r.json()["detail"]
    assert transfer_files(client) == []


def test_download_refused_when_it_would_not_fit(client):
    day = demo_day(client)["day"]
    client.hub._disk_free = lambda p: 10 * 1024 * 1024
    r = client.get(DOWN, params={"days": day})
    assert r.status_code == 507 and "free space" in r.json()["detail"]
    assert transfer_files(client) == []


def round_trip(client, other):
    day = demo_day(client)["day"]
    blob = client.get(DOWN, params={"days": day}).content
    return day, blob, other.post(UP, content=blob)


def test_upload_and_load_round_trip(client, other):
    _, blob, up = round_trip(client, other)
    assert up.status_code == 200, up.text
    info = up.json()
    assert info["new_shows"] == info["shows"] >= 1 and info["readings"] > 0
    assert len(transfer_files(other)) == 1
    r = other.post(LOAD, params={"token": info["token"]})
    assert r.status_code == 200 and r.json()["added"] == info["new_shows"] and r.json()["readings"] == info["readings"]
    assert transfer_files(other) == []
    mine, theirs = demo_day(client), demo_day(other)
    assert (mine["day"], mine["readings"]) == (theirs["day"], theirs["readings"])
    db = sqlite3.connect(other.hub.recorder.path)
    assert db.execute("SELECT COUNT(*) FROM markers WHERE label = 'Headliner on'").fetchone()[0] == 1
    assert db.execute("SELECT COUNT(*) FROM alarm_log").fetchone()[0] > 0
    db.close()


def test_loading_the_same_file_twice_changes_nothing(client, other):
    _, blob, up = round_trip(client, other)
    assert other.post(LOAD, params={"token": up.json()["token"]}).json()["added"] >= 1
    before = demo_day(other)["readings"]
    again = other.post(UP, content=blob).json()
    assert again["new_shows"] == 0
    r = other.post(LOAD, params={"token": again["token"]})
    assert r.json()["added"] == 0 and r.json()["skipped"] == again["shows"]
    assert demo_day(other)["readings"] == before


def test_token_is_one_use_and_validated(client, other):
    _, _, up = round_trip(client, other)
    token = up.json()["token"]
    assert other.post(LOAD, params={"token": "../../etc/passwd"}).status_code == 410
    assert other.post(LOAD, params={"token": "0" * 32}).status_code == 410
    assert other.post(DISCARD, params={"token": token}).status_code == 200
    assert transfer_files(other) == []
    assert other.post(LOAD, params={"token": token}).status_code == 410


def test_file_that_is_not_history_is_refused_and_removed(other, tmp_path):
    assert other.post(UP, content=b"").status_code == 422
    assert other.post(UP, content=b"just some text" * 100).status_code == 422
    plain = tmp_path / "plain.sqlite3"
    db = sqlite3.connect(plain)
    db.execute("CREATE TABLE shows (id INTEGER)")
    db.commit()
    db.close()
    assert other.post(UP, content=plain.read_bytes()).status_code == 422
    assert transfer_files(other) == []


def forged(tmp_path, client, edit):
    """A valid history file from the demo day, changed by ``edit(db)``."""
    day = demo_day(client)["day"]
    p = tmp_path / "forged.sqlite3"
    p.write_bytes(client.get(DOWN, params={"days": day}).content)
    db = sqlite3.connect(p)
    edit(db)
    db.commit()
    db.close()
    return p.read_bytes()


def test_file_with_a_trigger_is_refused(client, other, tmp_path):
    blob = forged(tmp_path, client, lambda db: db.execute(
        "CREATE TRIGGER t AFTER INSERT ON markers BEGIN DELETE FROM shows; END"))
    r = other.post(UP, content=blob)
    assert r.status_code == 422 and "never holds" in r.json()["detail"]
    assert transfer_files(other) == []


def test_file_with_impossible_readings_is_refused(client, other, tmp_path):
    blob = forged(tmp_path, client, lambda db: db.execute("UPDATE states SET value = 1e999 WHERE rowid = 1"))
    assert other.post(UP, content=blob).status_code == 422
    blob = forged(tmp_path, client, lambda db: db.execute("UPDATE states SET entity_id = ? WHERE rowid = 1", ("x" * 500,)))
    assert other.post(UP, content=blob).status_code == 422
    assert transfer_files(other) == []


def test_file_from_a_newer_stagewatch_is_refused(client, other, tmp_path):
    blob = forged(tmp_path, client, lambda db: db.execute("UPDATE export_info SET value = '999' WHERE key = 'schema'"))
    r = other.post(UP, content=blob)
    assert r.status_code == 422 and "newer" in r.json()["detail"]


def test_loaded_text_is_cleaned_and_nothing_can_act(client, other, tmp_path):
    def edit(db):
        db.execute("UPDATE markers SET label = ?, note = ? WHERE rowid = 1", ("Doors\x00\x07" + "x" * 900, "n" * 5000))
        db.execute("UPDATE shows SET name = ?", ("<b>Big</b>" + "y" * 500,))
        db.execute("UPDATE schedule_items SET marker = 1")
        db.execute("UPDATE schedule_items SET action = '{\"send\": 1}'")
    blob = forged(tmp_path, client, edit)
    token = other.post(UP, content=blob).json()["token"]
    assert other.post(LOAD, params={"token": token}).status_code == 200
    db = sqlite3.connect(other.hub.recorder.path)
    label, note = db.execute("SELECT label, note FROM markers WHERE label LIKE 'Doors%'").fetchone()
    assert "\x00" not in label and "\x07" not in label and len(label) <= 200 and len(note) <= 1000
    assert db.execute("SELECT MAX(LENGTH(name)) FROM shows").fetchone()[0] <= 80
    assert db.execute("SELECT COUNT(*) FROM schedule_items i JOIN shows s ON s.id = i.show_id "
                      "WHERE s.name LIKE '<b>Big%' AND i.action IS NOT NULL").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM schedule_items i JOIN shows s ON s.id = i.show_id "
                      "WHERE s.name LIKE '<b>Big%'").fetchone()[0] > 0
    db.close()


def test_load_refused_when_it_would_not_fit(client, other):
    _, _, up = round_trip(client, other)
    other.hub._disk_free = lambda p: 10 * 1024 * 1024
    r = other.post(LOAD, params={"token": up.json()["token"]})
    assert r.status_code == 507
    assert transfer_files(other) == []


def test_old_transfer_files_are_cleaned(tmp_path):
    d = tmp_path / hf.TRANSFER_DIR
    d.mkdir()
    old, new = d / "in-old", d / "in-new"
    old.write_bytes(b"x")
    new.write_bytes(b"x")
    import os
    import time
    os.utime(old, (time.time() - 7200, time.time() - 7200))
    assert hf.clean_transfer_dir(tmp_path) == 1
    assert not old.exists() and new.exists()


def test_admin_card_is_wired_and_uses_no_innerhtml():
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "src/stagewatch/web/static"
    js = (root / "history-card.js").read_text(encoding="utf-8")
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write", js)
    assert "history-card.js" in (root / "admin.html").read_text(encoding="utf-8")
    assert "SW.historyCard()" in (root / "admin.js").read_text(encoding="utf-8")


def test_upload_is_not_held_to_the_small_default_body_limit(other):
    r = other.post(UP, content=b"x" * (100 * 1024))
    assert r.status_code == 422          # refused as "not a history file", not 413 "too large"


def test_load_never_holds_the_write_lock_for_a_whole_show(client, other, monkeypatch):
    """Regression: a load held the write lock for a whole show, so the recorder's flush waited its full
    5 s on the event loop again and again.  Between batches another connection must be able to write."""
    monkeypatch.setattr(hf, "BATCH", 50)
    _, blob, up = round_trip(client, other)
    probe = sqlite3.connect(other.hub.recorder.path, timeout=0.05, check_same_thread=False)
    seen = {"writes": 0, "locked": 0}

    def probing_sleep(_s):   # runs between the loader's batches
        try:
            probe.execute("BEGIN IMMEDIATE")
            probe.rollback()
            seen["writes"] += 1
        except sqlite3.OperationalError:
            seen["locked"] += 1

    monkeypatch.setattr(hf, "time", types.SimpleNamespace(**{**vars(time), "sleep": probing_sleep}))
    r = other.post(LOAD, params={"token": up.json()["token"]})
    probe.close()
    assert r.status_code == 200, r.text
    assert seen["writes"] > 5 and seen["locked"] == 0, seen
    assert demo_day(other)["readings"] == demo_day(client)["readings"]


def test_load_that_stops_part_way_leaves_no_half_show(client, other, monkeypatch):
    _, blob, up = round_trip(client, other)
    monkeypatch.setattr(hf, "BATCH", 50)
    monkeypatch.setattr(hf, "PAUSE_S", 0)
    calls = {"n": 0}
    real = hf._copy_table

    def boom(*a, **k):
        calls["n"] += 1
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(hf, "_copy_table", boom)
    r = other.post(LOAD, params={"token": up.json()["token"]})
    assert r.status_code != 200 and calls["n"] == 1
    db = sqlite3.connect(other.hub.recorder.path)
    left = db.execute("SELECT COUNT(*) FROM states WHERE show_id IN "
                      "(SELECT id FROM shows WHERE name LIKE ?)", (hf.LOADING_PREFIX + "%",)).fetchone()[0]
    names = db.execute("SELECT COUNT(*) FROM shows WHERE name LIKE ?", (hf.LOADING_PREFIX + "%",)).fetchone()[0]
    assert (left, names) == (0, 0)
    assert db.execute("SELECT COUNT(*) FROM states WHERE show_id NOT IN (SELECT id FROM shows)").fetchone()[0] == 0
    db.close()
    monkeypatch.setattr(hf, "_copy_table", real)
    again = other.post(UP, content=blob).json()
    assert other.post(LOAD, params={"token": again["token"]}).json()["added"] >= 1


def test_day_left_half_loaded_by_a_kill_is_hidden_then_removed_at_start(client, other, monkeypatch):
    """Regression for an interrupted load: the half-written day must not show in the list, and the next
    start removes it."""
    _, blob, up = round_trip(client, other)
    monkeypatch.setattr(hf, "BATCH", 50)

    class Killed(BaseException):   # stands in for the process dying: no clean-up code gets to run
        pass

    def die(*a, **k):
        raise Killed

    monkeypatch.setattr(hf, "_discard_partial", lambda *a, **k: None)
    monkeypatch.setattr(hf, "_copy_table", die)
    with pytest.raises(Killed):
        hf.apply_file(other.hub.data_dir / hf.TRANSFER_DIR / next(f.name for f in transfer_files(other)),
                      other.hub.recorder.path, other.hub.config.site)
    db = sqlite3.connect(other.hub.recorder.path)
    assert hf.leftover_show_ids(db)
    assert all(hf.LOADING_PREFIX not in n for d in hf.list_days(db, other.hub.config.site)
               for n in [s["name"] for s in d["shows"]])
    assert all(hf.LOADING_PREFIX not in s["name"] for s in hf.list_days_shows(db, other.hub.config.site))
    db.close()
    monkeypatch.undo()
    other.hub._remove_half_loaded_days()
    import time
    for _ in range(100):
        db = sqlite3.connect(other.hub.recorder.path)
        left = (hf.leftover_show_ids(db), db.execute(
            "SELECT COUNT(*) FROM states WHERE show_id NOT IN (SELECT id FROM shows)").fetchone()[0])
        db.close()
        if left == ([], 0):
            break
        time.sleep(0.05)
    assert left == ([], 0)
