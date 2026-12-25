"""History files: list the recorded days, copy chosen days out to a file, and load such a file back in.

A history file is a small SQLite database holding only the chosen days (the shows of those days with
their readings, markers, alarm log, running order and imported device log rows) plus an ``export_info``
table that says what it is.  Nothing here ever deletes history.

Loading a file back is treated as untrusted input: the file is opened read-only, its structure is
checked against a fixed list, every value is checked and clipped on the way in, and nothing that can
act (OSC actions, settings, secrets, add-ons) is ever read from it.  A day that is already here (same
name and start time) is skipped, so loading the same file twice changes nothing.  Not yet tried on a
real show PC: see the notes in docs/admin/history-files.md.
"""

from __future__ import annotations

import logging
import math
import os
import re
import secrets
import shutil
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path

from . import sitetime
from .recorder import NAME_MAX, NOTE_MAX, valid_day
from .report.query import columns, open_readonly, tables
from ..version import DB_SCHEMA_VERSION

log = logging.getLogger(__name__)

FORMAT = 1
APP = "stagewatch-history"
TRANSFER_DIR = "transfer"           # inside the data folder; private; holds files in flight only
STALE_S = 3600.0                    # a leftover file in there this old is removed
EST_BYTES_PER_READING = 45          # rough size of one reading in the history file (for the figures shown)
MARGIN_BYTES = 200 * 1024 * 1024    # free space kept back when deciding whether a copy fits
MAX_UPLOAD_BYTES = 8 * 1024 ** 3
MAX_DAYS = 62                       # days in one download
MAX_ROWS = 60_000_000               # readings in one file we agree to load
BATCH = 20_000
TOKEN_RE = re.compile(r"^[0-9a-f]{32}$")
SQLITE_MAGIC = b"SQLite format 3\x00"
TEXT_MAX = 2000
DOC_MAX = 20_000
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# What is copied, in this order.  ``cols`` are required; ``opt`` are used when the file has them.
TABLES = {
    "shows": {"cols": ["id", "name", "started", "ended", "event_id", "day"], "opt": []},
    "events": {"cols": ["id", "name", "created", "ended"], "opt": []},
    "states": {"cols": ["show_id", "ts", "entity_id", "value"], "opt": []},
    "markers": {"cols": ["show_id", "ts", "label", "source"], "opt": ["hidden", "note"]},
    "alarm_log": {"cols": ["show_id", "ts", "alarm_id", "event", "level", "message"], "opt": []},
    "schedule_items": {"cols": ["show_id", "sort", "stage", "kind", "title", "planned_start", "planned_end",
                                "setlist", "updated"], "opt": ["actual_start", "actual_end", "marker"]},
    "device_log": {"cols": ["show_id", "ts", "proto", "source", "src_ip", "severity", "msg"],
                   "opt": ["last_ts", "repeat", "facility", "device_ts", "hostname", "app", "rule_id", "doc",
                           "import_id"]},
}


class HistoryFileError(Exception):
    """A problem the user can act on.  ``code`` is stable; the wording is fixed (never the caller's input)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


MESSAGES = {
    "no_database": "The history is not available.",
    "damaged": "The history file could not be read. Try a backup.",
    "no_days": "Pick at least one day.",
    "bad_day": "A day must be written YYYY-MM-DD.",
    "too_many_days": f"Pick at most {MAX_DAYS} days at a time.",
    "no_such_day": "There is no recorded history for one of those days.",
    "no_space": "There is not enough free space on this computer to make that file. Free some space, or pick fewer days.",
    "busy": "Another history copy is in progress. Try again in a moment.",
    "too_big": "That file is too big to load.",
    "not_history": "That is not a Stagewatch history file.",
    "newer": "That file was made by a newer Stagewatch. Update this computer first.",
    "unsafe": "That file holds things a history file never holds, so it was not loaded.",
    "bad_values": "That file holds readings that cannot be right, so it was not loaded.",
    "expired": "That upload has expired. Choose the file again.",
    "nothing_new": "Every day in that file is already here. Nothing was changed.",
    "failed": "The history could not be copied.",
}


# ------------------------------------------------------------------ disk
def human_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1000.0
    return str(n)


def disk_info(data_dir: Path, db_path: Path, days_recorded: int, low_bytes: int, free: int | None = None) -> dict:
    """Free space on the disk that holds the history, and how big the history is.  ``free`` is the figure
    the hub already uses for its low-disk notice.  ``days_left`` is only a guess from the average size of a
    recorded day so far (None until there is a day to average)."""
    u = shutil.disk_usage(data_dir)
    free = u.free if free is None else free
    db = sum(f.stat().st_size for f in (db_path, db_path.with_name(db_path.name + "-wal")) if f.is_file())
    out = {"total": u.total, "free": free, "used": u.total - free, "history": db,
           "low": free < low_bytes, "low_at": low_bytes, "days_left": None, "per_day": None}
    if days_recorded > 0 and db > 0:
        per_day = db / days_recorded
        out["per_day"] = int(per_day)
        out["days_left"] = max(0, int(max(free - low_bytes, 0) // per_day))
    return out


# ------------------------------------------------------------------ the days
def _day_of(show: dict, site) -> str:
    return show["day"] or sitetime.show_day(show["started"], site).isoformat()


def list_days(conn: sqlite3.Connection, site) -> list[dict]:
    """One entry per show day, newest first: the shows of that day, when it started and ended, and a
    rough size.  Reads only; the counts use the readings index."""
    cols = columns(conn, "shows")
    day_col = "day" if "day" in cols else "NULL"
    shows = [{"id": r[0], "name": r[1], "started": r[2], "ended": r[3], "day": r[4]}
             for r in conn.execute(f"SELECT id, name, started, ended, {day_col} FROM shows ORDER BY id")
             if not str(r[1]).startswith(LOADING_PREFIX)]
    counts = dict(conn.execute("SELECT show_id, COUNT(*) FROM states GROUP BY show_id").fetchall())
    days: dict[str, dict] = {}
    for s in shows:
        d = days.setdefault(_day_of(s, site), {"day": _day_of(s, site), "shows": [], "started": s["started"],
                                               "ended": s["ended"], "readings": 0})
        d["shows"].append({"id": s["id"], "name": s["name"]})
        d["started"] = min(d["started"], s["started"])
        d["ended"] = None if (d["ended"] is None or s["ended"] is None) else max(d["ended"], s["ended"])
        d["readings"] += counts.get(s["id"], 0)
    for d in days.values():
        d["bytes"] = d["readings"] * EST_BYTES_PER_READING
    return sorted(days.values(), key=lambda d: d["day"], reverse=True)


def parse_days(raw: str) -> list[str]:
    items = sorted({p.strip() for p in (raw or "").split(",") if p.strip()})
    if not items:
        raise HistoryFileError("no_days")
    if len(items) > MAX_DAYS:
        raise HistoryFileError("too_many_days")
    try:
        return [valid_day(i) for i in items]  # type: ignore[misc]
    except ValueError:
        raise HistoryFileError("bad_day") from None


def transfer_dir(data_dir: Path) -> Path:
    d = Path(data_dir) / TRANSFER_DIR
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    return d


def clean_transfer_dir(data_dir: Path, max_age_s: float = STALE_S, now: float | None = None) -> int:
    """Remove files left in the transfer folder by an interrupted copy or upload.  Only ever touches
    files in that one folder."""
    d = Path(data_dir) / TRANSFER_DIR
    if not d.is_dir():
        return 0
    now = time.time() if now is None else now
    gone = 0
    for p in d.iterdir():
        try:
            if p.is_file() and now - p.stat().st_mtime >= max_age_s:
                p.unlink()
                gone += 1
        except OSError:
            continue
    return gone


def need_space(free: int, wanted: int) -> None:
    if free < wanted + MARGIN_BYTES:
        raise HistoryFileError("no_space")


# ------------------------------------------------------------------ export
def export_days(db_path: Path, site, days: list[str], dest: Path, deadline_s: float = 900.0) -> dict:
    """Write the chosen days to ``dest`` (a new file).  Returns {"shows", "readings", "days", "bytes"}.
    Reads the history through a read-only connection, so a running Stagewatch is never held up."""
    src = open_readonly(db_path, deadline_s)
    try:
        wanted = set(days)
        shows = [s for s in list_days_shows(src, site) if s["day"] in wanted]
        if {s["day"] for s in shows} != wanted:
            raise HistoryFileError("no_such_day")
        return _copy(src, Path(dest), shows, [s["id"] for s in shows], tables(src))
    finally:
        src.close()


def list_days_shows(conn: sqlite3.Connection, site) -> list[dict]:
    cols = columns(conn, "shows")
    day_col = "day" if "day" in cols else "NULL"
    ev_col = "event_id" if "event_id" in cols else "NULL"
    rows = conn.execute(f"SELECT id, name, started, ended, {ev_col}, {day_col} FROM shows ORDER BY id").fetchall()
    out = []
    for r in rows:
        if str(r[1]).startswith(LOADING_PREFIX):
            continue   # a load is writing it now, or was cut off and start-up removes it
        s = {"id": r[0], "name": r[1], "started": r[2], "ended": r[3], "event_id": r[4], "day": r[5]}
        s["day"] = _day_of(s, site)
        out.append(s)
    return out


def _copy(src: sqlite3.Connection, dest: Path, shows: list[dict], ids: list[int],
          have_tables: set[str]) -> dict:
    out = sqlite3.connect(str(dest))
    try:
        out.execute("PRAGMA journal_mode=OFF")
        out.execute("PRAGMA synchronous=OFF")
        # Build the same tables as the live history (their own DDL), then fill them from the chosen shows.
        ddl = {r[0]: r[1] for r in src.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'table' AND sql IS NOT NULL")}
        for name in TABLES:
            if name in have_tables and name in ddl:
                out.execute(ddl[name])
        marks = ",".join("?" * len(ids))
        counts = {}
        for s in shows:   # the day is written out so it keeps the label it has here
            out.execute("INSERT INTO shows (id, name, started, ended, event_id, day) VALUES (?,?,?,?,?,?)",
                        (s["id"], s["name"], s["started"], s["ended"], s["event_id"], s["day"]))
        counts["shows"] = len(shows)
        ev_ids = sorted({s["event_id"] for s in shows if s["event_id"] is not None})
        if ev_ids and "events" in have_tables:
            q = ",".join("?" * len(ev_ids))
            cols = ", ".join(TABLES["events"]["cols"])
            out.executemany(f"INSERT INTO events ({cols}) VALUES (?,?,?,?)",
                            src.execute(f"SELECT {cols} FROM events WHERE id IN ({q})", ev_ids).fetchall())
        for name, spec in TABLES.items():
            if name in ("shows", "events") or name not in have_tables:
                continue
            have = columns(src, name)
            cols = [c for c in spec["cols"] + spec["opt"] if c in have]
            names = ", ".join(cols)
            n = 0
            cur = src.execute(f"SELECT {names} FROM {name} WHERE show_id IN ({marks})", ids)
            insert = f"INSERT INTO {name} ({names}) VALUES ({','.join('?' * len(cols))})"
            while True:
                chunk = cur.fetchmany(BATCH)
                if not chunk:
                    break
                out.executemany(insert, chunk)
                n += len(chunk)
            counts[name] = n
        out.execute("CREATE TABLE export_info (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        info = {"app": APP, "format": str(FORMAT), "schema": str(DB_SCHEMA_VERSION),
                "created": str(int(time.time())), "days": ",".join(sorted({s["day"] for s in shows}))}
        out.executemany("INSERT INTO export_info VALUES (?,?)", info.items())
        out.execute(f"PRAGMA user_version = {int(DB_SCHEMA_VERSION)}")
        out.commit()
    finally:
        out.close()
    try:
        os.chmod(dest, 0o600)
    except OSError:
        pass
    return {"shows": len(shows), "readings": counts.get("states", 0), "days": sorted({s["day"] for s in shows}),
            "bytes": Path(dest).stat().st_size}


# ------------------------------------------------------------------ load: check
def _text(v, cap: int = TEXT_MAX) -> str:
    return _CTRL.sub("", v if isinstance(v, str) else "")[:cap]


def _num(v) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
    return f if math.isfinite(f) and abs(f) < 1e12 else None


def _open_untrusted(path: Path, deadline_s: float) -> sqlite3.Connection:
    p = Path(path)
    try:
        with open(p, "rb") as f:
            if f.read(16) != SQLITE_MAGIC:
                raise HistoryFileError("not_history")
    except OSError:
        raise HistoryFileError("not_history") from None
    try:
        conn = sqlite3.connect(f"{p.resolve().as_uri()}?mode=ro&immutable=1", uri=True, timeout=5.0)
        conn.execute("PRAGMA trusted_schema = OFF")
        conn.execute("PRAGMA query_only = 1")
        conn.execute("PRAGMA cell_size_check = ON")
        limit = time.monotonic() + deadline_s
        conn.set_progress_handler(lambda: 1 if time.monotonic() > limit else 0, 50000)
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
    except sqlite3.Error:
        raise HistoryFileError("not_history") from None
    return conn


def check_file(path: Path, deadline_s: float = 900.0) -> dict:
    """Check an uploaded file without changing anything.  Returns what is in it, or raises
    HistoryFileError.  Wording never repeats anything from the file."""
    conn = _open_untrusted(path, deadline_s)
    try:
        try:
            objs = conn.execute("SELECT type, name, sql FROM sqlite_master").fetchall()
            for typ, name, sql in objs:
                if typ in ("trigger", "view") or (sql and "virtual table" in sql.lower()):
                    raise HistoryFileError("unsafe")
            have = {n for t, n, _ in objs if t == "table"}
            if "export_info" not in have or not {"shows", "states"} <= have:
                raise HistoryFileError("not_history")
            info = dict(conn.execute("SELECT key, value FROM export_info").fetchall())
            if info.get("app") != APP or info.get("format") != str(FORMAT):
                raise HistoryFileError("not_history")
            try:
                schema = int(info.get("schema", "0"))
            except ValueError:
                raise HistoryFileError("not_history") from None
            if schema > DB_SCHEMA_VERSION:
                raise HistoryFileError("newer")
            for name, spec in TABLES.items():
                if name in have and not set(spec["cols"]) <= columns(conn, name):
                    raise HistoryFileError("not_history")
            ok = conn.execute("PRAGMA quick_check(1)").fetchall()
            if ok != [("ok",)]:
                raise HistoryFileError("damaged")
            readings = conn.execute("SELECT COUNT(*) FROM states").fetchone()[0]
            if readings > MAX_ROWS:
                raise HistoryFileError("too_big")
            bad = conn.execute(
                "SELECT COUNT(*) FROM states WHERE typeof(ts) NOT IN ('real','integer') OR ts < 0 OR ts > 1e12 "
                "OR typeof(entity_id) != 'text' OR length(entity_id) > 200 OR typeof(show_id) != 'integer' "
                "OR (value IS NOT NULL AND (typeof(value) NOT IN ('real','integer') OR abs(value) > 1e12))"
            ).fetchone()[0]
            if bad:
                raise HistoryFileError("bad_values")
            shows = conn.execute("SELECT id, name, started, ended, day FROM shows ORDER BY started").fetchall()
        except sqlite3.Error:
            raise HistoryFileError("damaged") from None
        listed = []
        for sid, name, started, ended, day in shows:
            if _num(started) is None or (ended is not None and _num(ended) is None) or not isinstance(sid, int):
                raise HistoryFileError("bad_values")
            try:
                d = valid_day(day) if day else None
            except ValueError:
                raise HistoryFileError("bad_values") from None
            listed.append({"id": sid, "name": _text(name, NAME_MAX).strip() or "Show", "started": float(started),
                           "ended": None if ended is None else float(ended), "day": d})
        if not listed:
            raise HistoryFileError("not_history")
        return {"shows": listed, "readings": readings, "schema": schema,
                "days": sorted({s["day"] or "" for s in listed} - {""})}
    finally:
        conn.close()


# ------------------------------------------------------------------ load: apply
def _existing_keys(db: sqlite3.Connection) -> set[tuple[str, int]]:
    return {(r[0], round(r[1])) for r in db.execute("SELECT name, started FROM shows")}


def _event_for(db: sqlite3.Connection, src: sqlite3.Connection, event_id, cache: dict) -> int | None:
    if event_id is None or "events" not in tables(src):
        return None
    if event_id in cache:
        return cache[event_id]
    row = src.execute("SELECT name, created, ended FROM events WHERE id = ?", (event_id,)).fetchone()
    new = None
    if row is not None and _num(row[1]) is not None:
        name = _text(row[0], NAME_MAX).strip() or "Event"
        found = db.execute("SELECT id FROM events WHERE name = ? AND ABS(created - ?) < 1", (name, row[1])).fetchone()
        if found:
            new = found[0]
        else:
            ended = _num(row[2]) if row[2] is not None else None
            new = db.execute("INSERT INTO events (name, created, ended) VALUES (?, ?, ?)",
                             (name, float(row[1]), ended if ended is not None else float(row[1]))).lastrowid
    cache[event_id] = new
    return new


# A show being loaded is written in short transactions (a few thousand rows at a time) under this
# name, so the write lock is never held for a whole show and the live recorder is never kept waiting.
# The real name is put back in the last step, so a show is still whole or not there: a load that stops
# part way removes what it wrote, and a crash leaves rows under this name that the next load removes.
LOADING_PREFIX = "\u2063loading\u2063 "
PAUSE_S = 0.02   # between batches, so the recorder's flush gets the lock
_DELETE_BATCH = 20_000


def _discard_partial(db: sqlite3.Connection, show_id: int) -> None:
    """Remove a half-loaded show in small steps."""
    while True:
        db.execute("BEGIN IMMEDIATE")
        gone = db.execute("DELETE FROM states WHERE rowid IN (SELECT rowid FROM states WHERE show_id = ? LIMIT ?)",
                          (show_id, _DELETE_BATCH)).rowcount
        db.commit()
        if gone < _DELETE_BATCH:
            break
        time.sleep(PAUSE_S)
    db.execute("BEGIN IMMEDIATE")
    for name in ("markers", "alarm_log", "schedule_items", "device_log"):
        try:
            db.execute(f"DELETE FROM {name} WHERE show_id = ?", (show_id,))
        except sqlite3.Error:
            pass
    db.execute("DELETE FROM shows WHERE id = ?", (show_id,))
    db.commit()


def leftover_show_ids(db: sqlite3.Connection) -> list[int]:
    """Shows a load left half written (the server was stopped part way)."""
    return [r[0] for r in db.execute("SELECT id FROM shows WHERE substr(name, 1, ?) = ?",
                                     (len(LOADING_PREFIX), LOADING_PREFIX)).fetchall()]


def _discard_leftovers(db: sqlite3.Connection) -> None:
    for sid in leftover_show_ids(db):
        _discard_partial(db, sid)


def discard_leftovers(db_path: Path, ids: list[int]) -> None:
    """Remove the half-written shows with these ids (taken at start-up, before any new load can begin)."""
    db = sqlite3.connect(str(db_path), timeout=60.0, isolation_level=None)
    try:
        for sid in ids:
            _discard_partial(db, sid)
    finally:
        db.close()


def apply_file(path: Path, db_path: Path, site, progress: Callable[[str], None] | None = None,
               deadline_s: float = 3600.0) -> dict:
    """Copy every day in a checked file that is not already here into the history, one show at a time
    (a show goes in whole or not at all; loading again carries on where it stopped).  Uses its own
    connection and writes in short transactions with a pause between them, so the recorder keeps
    recording while a long day is loaded."""
    info = check_file(path, deadline_s)
    src = _open_untrusted(path, deadline_s)
    db = sqlite3.connect(str(db_path), timeout=60.0, isolation_level=None)
    added = skipped = readings = 0
    new_id = None
    try:
        _discard_leftovers(db)
        have = _existing_keys(db)
        src_tables = tables(src)
        events: dict = {}
        for s in info["shows"]:
            if (s["name"], round(s["started"])) in have:
                skipped += 1
                continue
            new_id = None
            try:
                db.execute("BEGIN IMMEDIATE")
                ended = s["ended"] if s["ended"] is not None else s["started"]
                event_id = None
                if "event_id" in columns(src, "shows"):
                    event_id = _event_for(db, src, src.execute("SELECT event_id FROM shows WHERE id = ?",
                                                               (s["id"],)).fetchone()[0], events)
                day = s["day"] or sitetime.show_day(s["started"], site).isoformat()
                new_id = db.execute("INSERT INTO shows (name, started, ended, event_id, day) VALUES (?,?,?,?,?)",
                                    (LOADING_PREFIX + s["name"], s["started"], ended, event_id, day)).lastrowid
                db.commit()
                readings_here = _copy_states(src, db, s["id"], new_id)
                db.execute("BEGIN IMMEDIATE")
                for name in ("markers", "alarm_log", "schedule_items", "device_log"):
                    if name in src_tables:
                        _copy_table(name, src, db, s["id"], new_id)
                db.execute("UPDATE shows SET name = ? WHERE id = ?", (s["name"], new_id))
                db.commit()
                readings += readings_here
                new_id = None
                added += 1
                have.add((s["name"], round(s["started"])))
                if progress:
                    progress(f"{added} of {len(info['shows'])}")
            except BaseException:
                try:
                    if db.in_transaction:
                        db.rollback()
                    if new_id is not None:
                        _discard_partial(db, new_id)
                except sqlite3.Error:
                    log.warning("could not remove a half-loaded show; the next load removes it")
                raise
    except sqlite3.Error:
        log.warning("loading a history file stopped part way (%d shows added)", added)
        raise HistoryFileError("failed") from None
    finally:
        src.close()
        db.close()
    return {"added": added, "skipped": skipped, "readings": readings}


def _copy_states(src: sqlite3.Connection, db: sqlite3.Connection, old: int, new: int) -> int:
    n = 0
    cur = src.execute("SELECT ts, entity_id, value FROM states WHERE show_id = ? ORDER BY ts", (old,))
    while True:
        chunk = cur.fetchmany(BATCH)
        if not chunk:
            return n
        rows = [(new, float(ts), _text(eid, 200), None if v is None else float(v)) for ts, eid, v in chunk]
        db.execute("BEGIN IMMEDIATE")   # one short write per batch; the lock is free in between
        db.executemany("INSERT INTO states (show_id, ts, entity_id, value) VALUES (?,?,?,?)", rows)
        db.commit()
        n += len(chunk)
        time.sleep(PAUSE_S)


def _copy_table(name: str, src: sqlite3.Connection, db: sqlite3.Connection, old: int, new: int) -> None:
    have = columns(src, name)
    cols = [c for c in TABLES[name]["cols"] + TABLES[name]["opt"] if c in have and c != "show_id"]
    for row in src.execute(f"SELECT {', '.join(cols)} FROM {name} WHERE show_id = ?", (old,)):
        rec = dict(zip(cols, row, strict=True))
        clean = _clean_row(name, rec)
        if clean is None:
            continue
        keys = ", ".join(["show_id", *clean])
        db.execute(f"INSERT INTO {name} ({keys}) VALUES ({','.join('?' * (len(clean) + 1))})", (new, *clean.values()))


def _clean_row(name: str, r: dict) -> dict | None:
    """One row made safe: fixed types, capped text, and nothing that acts (no OSC actions)."""
    def num(k, default=None):
        v = _num(r.get(k))
        return default if v is None else v

    def integer(k, default=0, lo=-1_000_000, hi=1_000_000):
        v = _num(r.get(k))
        return default if v is None else int(max(lo, min(hi, v)))

    if name == "markers":
        ts = _num(r.get("ts"))
        if ts is None:
            return None
        return {"ts": ts, "label": _text(r.get("label"), 200), "source": _text(r.get("source"), 80),
                "hidden": 1 if r.get("hidden") else 0, "note": _text(r.get("note"), NOTE_MAX)}
    if name == "alarm_log":
        ts = _num(r.get("ts"))
        if ts is None:
            return None
        return {"ts": ts, "alarm_id": _text(r.get("alarm_id"), 200), "event": _text(r.get("event"), 80),
                "level": integer("level", 0, 0, 10), "message": _text(r.get("message"), TEXT_MAX)}
    if name == "schedule_items":
        start = _num(r.get("planned_start"))
        if start is None:
            return None
        return {"sort": integer("sort"), "stage": _text(r.get("stage"), 120), "kind": _text(r.get("kind"), 30) or "other",
                "title": _text(r.get("title"), 200) or "Item", "planned_start": start, "planned_end": num("planned_end"),
                "setlist": _text(r.get("setlist"), 256 * 1024), "updated": num("updated", start),
                "actual_start": num("actual_start"), "actual_end": num("actual_end"), "marker": None}
    if name == "device_log":
        ts = _num(r.get("ts"))
        if ts is None:
            return None
        doc = r.get("doc")
        return {"ts": ts, "last_ts": num("last_ts"), "repeat": integer("repeat", 1, 1, 10_000_000),
                "proto": "vendor_log" if r.get("proto") == "vendor_log" else "syslog",
                "source": _text(r.get("source"), 200), "src_ip": _text(r.get("src_ip"), 64),
                "severity": integer("severity", 6, 0, 7), "facility": None, "device_ts": num("device_ts"),
                "hostname": _text(r.get("hostname"), 200), "app": _text(r.get("app"), 200),
                "msg": _text(r.get("msg"), TEXT_MAX), "rule_id": _text(r.get("rule_id"), 80),
                "doc": _text(doc, DOC_MAX) if isinstance(doc, str) else None,
                "import_id": _text(r.get("import_id"), 80) or None}
    return None


def new_token() -> str:
    return secrets.token_hex(16)
