"""SQLite recorder: events and shows, entity state history, markers, alarm log, hub runs.

Writes are buffered and flushed on a timer so a burst of sensor updates
costs one transaction, and WAL mode keeps readers (history queries from
dashboards) from blocking the writer.
"""

from __future__ import annotations

import calendar
import json
import logging
import os
import re
import sqlite3
import time
import unicodedata
from datetime import date
from pathlib import Path

from ..version import DB_SCHEMA_VERSION
from .model import Marker

log = logging.getLogger(__name__)

# v1 DDL. Never edit: v1 databases were created with exactly this, and fresh databases start here
# too before the migration steps below bring them up to date.
_SCHEMA = """
CREATE TABLE IF NOT EXISTS shows (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    started REAL NOT NULL,
    ended REAL
);
CREATE TABLE IF NOT EXISTS states (
    show_id INTEGER NOT NULL,
    ts REAL NOT NULL,
    entity_id TEXT NOT NULL,
    value REAL
);
CREATE INDEX IF NOT EXISTS idx_states_entity_ts ON states (show_id, entity_id, ts);
CREATE TABLE IF NOT EXISTS markers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    show_id INTEGER NOT NULL,
    ts REAL NOT NULL,
    label TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS alarm_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    show_id INTEGER NOT NULL,
    ts REAL NOT NULL,
    alarm_id TEXT NOT NULL,
    event TEXT NOT NULL,
    level INTEGER NOT NULL,
    message TEXT NOT NULL DEFAULT ''
);
"""

# ---- DB v2 (0.3.0): everything 0.3.0-0.5.0 need, created at once so later releases need no bump.
# Tables nothing writes yet: spl_limit_revisions (0.4.0), device_log (syslog receiver / imported
# vendor logs), and schedule_items.actual_* ("Started now", later). Every statement is idempotent.
_V2_TABLES = [
    """CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    created REAL NOT NULL,
    ended REAL,
    logo_on_dark TEXT NOT NULL DEFAULT 'as_is',
    logo_show_on_admin INTEGER NOT NULL DEFAULT 1,
    logo_show_on_index INTEGER NOT NULL DEFAULT 1
)""",
    """CREATE TABLE IF NOT EXISTS schedule_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    show_id INTEGER NOT NULL,
    sort INTEGER NOT NULL DEFAULT 0,
    stage TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'other',
    title TEXT NOT NULL,
    planned_start REAL NOT NULL,
    planned_end REAL,
    setlist TEXT NOT NULL DEFAULT '',
    actual_start REAL,
    actual_end REAL,
    updated REAL NOT NULL
)""",
    "CREATE INDEX IF NOT EXISTS idx_schedule_show ON schedule_items (show_id, planned_start)",
    """CREATE TABLE IF NOT EXISTS spl_limit_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL,
    show_id INTEGER,
    rev INTEGER NOT NULL,
    saved_at REAL NOT NULL,
    entered_by TEXT NOT NULL DEFAULT '',
    change_note TEXT NOT NULL DEFAULT '',
    copied_from_event INTEGER,
    doc TEXT NOT NULL
)""",
    "CREATE INDEX IF NOT EXISTS idx_spl_scope ON spl_limit_revisions (event_id, show_id, rev)",
    """CREATE TABLE IF NOT EXISTS device_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    show_id INTEGER NOT NULL,
    ts REAL NOT NULL,
    last_ts REAL,
    repeat INTEGER NOT NULL DEFAULT 1,
    proto TEXT NOT NULL DEFAULT 'syslog',
    source TEXT NOT NULL,
    src_ip TEXT NOT NULL,
    severity INTEGER NOT NULL,
    facility INTEGER,
    device_ts REAL,
    hostname TEXT NOT NULL DEFAULT '',
    app TEXT NOT NULL DEFAULT '',
    msg TEXT NOT NULL,
    rule_id TEXT NOT NULL DEFAULT '',
    doc TEXT,
    import_id TEXT
)""",
    "CREATE INDEX IF NOT EXISTS idx_device_log_show_ts ON device_log (show_id, ts)",
    "CREATE INDEX IF NOT EXISTS idx_device_log_show_src ON device_log (show_id, source, ts)",
    "CREATE INDEX IF NOT EXISTS idx_device_log_import ON device_log (import_id)",
    """CREATE TABLE IF NOT EXISTS hub_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started REAL NOT NULL,
    last_seen REAL NOT NULL,
    stopped REAL,
    stop_reason TEXT NOT NULL DEFAULT '',
    version TEXT NOT NULL DEFAULT '',
    doc TEXT
)""",
    "CREATE INDEX IF NOT EXISTS idx_hub_runs_started ON hub_runs (started)",
    """CREATE TABLE IF NOT EXISTS entity_meta (
    entity_id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    unit TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    device_name TEXT NOT NULL DEFAULT '',
    area TEXT NOT NULL DEFAULT '',
    updated REAL NOT NULL,
    doc TEXT
)""",
]
_V2_SHOW_COLUMNS = [
    ("event_id", "ALTER TABLE shows ADD COLUMN event_id INTEGER REFERENCES events(id)"),
    ("day", "ALTER TABLE shows ADD COLUMN day TEXT"),  # 'YYYY-MM-DD' site-local; NULL = derive from started
]

# ---- DB v3: marker notes and hiding, the per-item schedule marker setting, and the record of
# which schedule moments have been settled (so a restart or a re-save never marks one twice).
_V3_COLUMNS = [
    ("markers", "hidden", "ALTER TABLE markers ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0"),
    ("markers", "note", "ALTER TABLE markers ADD COLUMN note TEXT NOT NULL DEFAULT ''"),
    # NULL = the default for the item's kind (schedule.MARKER_KINDS); 0 or 1 = the admin's choice.
    ("schedule_items", "marker", "ALTER TABLE schedule_items ADD COLUMN marker INTEGER"),
]
_V3_TABLES = [
    # One row per schedule moment (item start or end) once it has been settled: marker_id is the
    # marker added for it, or NULL when none was (switched off when the moment came).
    """CREATE TABLE IF NOT EXISTS schedule_marks (
    show_id INTEGER NOT NULL,
    item_id INTEGER NOT NULL,
    edge TEXT NOT NULL,
    ts REAL NOT NULL,
    marker_id INTEGER,
    settled REAL NOT NULL,
    PRIMARY KEY (show_id, item_id, edge)
)""",
]

# ---- DB v4 (0.4.0): OSC actions. The action document of a schedule row (JSON, NULL = none) and
# the action log: one row per send, miss or skip. A schedule run (source 'schedule') is unique per
# (show, item, phase), which is the "never fire twice" lock; threshold and test runs repeat.
_V4_COLUMNS = [
    ("schedule_items", "action", "ALTER TABLE schedule_items ADD COLUMN action TEXT"),
]
_V4_TABLES = [
    """CREATE TABLE IF NOT EXISTS action_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    show_id INTEGER NOT NULL,
    source TEXT NOT NULL,
    ref TEXT NOT NULL,
    phase TEXT NOT NULL,
    due REAL NOT NULL,
    fired REAL,
    status TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    target TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    who TEXT NOT NULL DEFAULT ''
)""",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_action_runs_schedule ON action_runs (show_id, ref, phase) "
    "WHERE source = 'schedule'",
    "CREATE INDEX IF NOT EXISTS idx_action_runs_show ON action_runs (show_id, id)",
]

# The copy is named for the version this build upgrades to ("pre-v3": the database as it was before
# it became v3). Older copies ("pre-v2...") count towards the same limit.
SAFETY_COPY_SUFFIX = f".pre-v{DB_SCHEMA_VERSION}.bak"
SAFETY_COPY_GLOB = ".pre-v*.bak"
SAFETY_COPY_KEEP = 2  # outside the updater's backup retention, so bounded here
NOTE_MAX = 1000  # characters in a marker note
UPDATER_BACKUP_MAX_AGE_S = 3600.0
HEARTBEAT_S = 30.0
YOUNG_SHOW_STEP_S = 86400.0   # a clock step this big forward ...
YOUNG_SHOW_AGE_S = 3600.0     # ... moves the start of a show this young with it
# Thinning of the stored readings (rows only; the schema is unchanged and old dense data reads as before).
# A reading that has not changed is written again only after this long: a "still alive" row, so charts,
# the reports and the stale check see the source was there. It stays well inside the report's HOLD_S
# (120 s) and chart gap (90 s), and a source that goes quiet is still a real gap, never filled in.
UNCHANGED_HEARTBEAT_S = 60.0
# The calculated site values (average, speed of sound, dew point...) are offered every second and wobble
# in the last digit: a changed one is written at most this often. The newest value is never dropped,
# it is written at the next chance, so nothing stays stuck on an old figure.
SITE_MIN_INTERVAL_S = 10.0
# A stored reading counts for the time until the next stored reading, but for no more than this long when
# charts and trends average it: a flat stretch is one row a minute and a changing one a row a second, so
# averaging rows would let the busy part count far too much. Beyond this a source went quiet, and the
# time is not counted (it stays a gap, never filled in). Dense old data (a row a second) is unchanged.
AVG_HOLD_S = 90.0
CHECKPOINT_S = 60.0
MAX_PENDING_ROWS = 200_000  # ~1.5 h of 35 rows/s kept in memory while the DB refuses writes
RAW_SHOW_SLACK_S = 3600.0  # raw_states: a show is still searched this long after its recorded end
STOP_REASONS = ("stop", "update", "rollback")
# Written on the NEXT start for a run that never stopped cleanly but ended before the computer
# last started (restart or power loss), so it is not counted as a Stagewatch crash.
REASON_POWER_OR_RESTART = "power_or_restart"
NAME_MAX = 80
_DAY_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


def _action_doc(text: str | None) -> dict | None:
    if not text:
        return None
    try:
        doc = json.loads(text)
        return doc if isinstance(doc, dict) else None
    except ValueError:
        return None


def clean_name(name: str, what: str = "name") -> str:
    name = (name or "").strip()
    if not 1 <= len(name) <= NAME_MAX:
        raise ValueError(f"{what} must be 1-{NAME_MAX} characters")
    return name


def valid_day(day: str | None) -> str | None:
    """'YYYY-MM-DD' (a real calendar date) or None (= derive the day from the show's start)."""
    if day is None:
        return None
    if not isinstance(day, str) or not _DAY_RE.fullmatch(day):
        raise ValueError("day must be YYYY-MM-DD")
    date.fromisoformat(day)  # ValueError for 2026-02-30
    return day


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def updater_backup_covers(db_path: Path, env=None, now: float | None = None,
                          version: int | None = None) -> bool:
    """True only when the updater has just taken a backup of exactly this database for the code
    now running, so the pre-upgrade safety copy can be skipped (it costs time and disk inside the
    launcher's health window).  Anything unsure means "make the safety copy".  All of:

    - a supervised start (the launcher's state dir is in the environment);
    - no pending update file (the launcher removes it before a trial start);
    - the newest backup record contains the database, was made for an update *to* the commit
      we are running, and is less than an hour old;
    - no update/rollback result has been recorded since that backup (a result means the backup
      belongs to an update that already ran, e.g. update, roll back, then check out again);
    - the backup is in this database's own data folder (the emulate subfolder is never backed
      up), passes ``backup.verify_backup`` (sha256 against the admin-only record, no symlinks)
      and is at the same schema version as the database about to be upgraded (``version``; by
      default read from the database itself), which must be older than this build's."""
    from .. import updater_common as uc
    env = os.environ if env is None else env
    sd = env.get(uc.ENV_STATE_DIR)
    if env.get(uc.ENV_SUPERVISED) != "1" or not sd:
        return False
    try:
        from ..backup import DB_NAME, list_backups, verify_backup
        sd = Path(sd)
        head = uc.read_head_file(_repo_root())
        manifests = list_backups(sd)
        if not head or not manifests or uc.pending_path(sd).exists():
            return False
        m = manifests[-1]
        fmt = "%Y-%m-%dT%H:%M:%SZ"
        created = calendar.timegm(time.strptime(m.get("created", ""), fmt))
        now = time.time() if now is None else now
        if DB_NAME not in m["files"] or m.get("to_sha") != head                 or not -300 <= now - created <= UPDATER_BACKUP_MAX_AGE_S:
            return False
        for e in uc.load_history(sd):
            ts = e.get("ts")
            if not isinstance(ts, str) or calendar.timegm(time.strptime(ts, fmt)) >= created:
                return False
        data_dir = Path(db_path).parent
        if version is None:
            version = _read_user_version(Path(db_path))
        if not 1 <= version < DB_SCHEMA_VERSION:
            return False
        verify_backup(data_dir, sd, m["id"])
        copy = data_dir / "backups" / m["id"] / DB_NAME
        return _read_user_version(copy) == version
    except Exception:  # noqa: BLE001 - unsure means "make the safety copy"
        return False


def _read_user_version(path: Path) -> int:
    ro = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        return ro.execute("PRAGMA user_version").fetchone()[0]
    finally:
        ro.close()


def clean_note(note: object) -> str:
    """A marker note: plain text, at most NOTE_MAX characters after trimming. New lines are kept
    (\\r\\n and \\r become \\n); other control or format characters are refused. Fixed-text
    errors, never the input."""
    if not isinstance(note, str):
        raise ValueError("A note must be text")
    note = note.replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(note) > NOTE_MAX:
        raise ValueError(f"Notes can be up to {NOTE_MAX:,} characters")
    if any(ch != "\n" and unicodedata.category(ch) in ("Cc", "Cf") for ch in note):
        raise ValueError("Notes can't contain hidden or control characters (new lines are fine)")
    return note


# SQLite result codes (the low byte of an extended code) that mean the file itself is damaged.
_SQLITE_CORRUPT, _SQLITE_NOTADB = 11, 26


class _Damaged(sqlite3.DatabaseError):
    """The start-up quick check found damage in a database that opened."""


def _is_damage(exc: sqlite3.DatabaseError) -> bool:
    if isinstance(exc, _Damaged):
        return True
    if isinstance(exc, (sqlite3.OperationalError, sqlite3.IntegrityError, sqlite3.ProgrammingError,
                        sqlite3.InterfaceError, sqlite3.NotSupportedError)):
        return False        # busy, locked, full, read-only, a failed migration step ... not damage
    code = getattr(exc, "sqlite_errorcode", None)
    if code is not None:
        return (code & 0xFF) in (_SQLITE_CORRUPT, _SQLITE_NOTADB)
    text = str(exc).lower()
    return "malformed" in text or "not a database" in text


# The start-up check runs before the server answers, and the launcher restarts a server that has not
# answered after about four minutes.  A history too big to check in this time is opened without it.
QUICK_CHECK_BUDGET_S = 45.0
QUICK_CHECK_STEP = 1000     # SQLite virtual machine steps between looks at the clock


def open_recorder(path: Path) -> Recorder:
    """Open the history database; if the file itself is damaged, set it aside and start a new one.

    A database that SQLite reports as "not a database" or "malformed" used to stop Stagewatch
    starting at all.  The damaged file (and its -wal/-shm) is renamed ``<name>.corrupt-<stamp>``,
    never deleted, so it can still be sent for recovery, and a fresh database is created.  Only
    genuine damage is treated this way: busy, locked, read-only or out-of-space conditions, a failed
    migration step and a database from a newer build are raised as before and the file is left alone."""
    path = Path(path)
    try:
        rec = Recorder(path)
        # A bit-rotted file can open without complaint.  Pages are only likely to be damaged after a
        # power cut or a kill, so the (slower on a big file) quick check is made when the last run
        # did not stop cleanly.
        if rec.last_run_unclean():
            problem = rec.quick_check(QUICK_CHECK_BUDGET_S)
            if problem is None:
                rec.check_skipped = True
                log.warning("The history file was not checked at start-up: the last run did not stop "
                            "cleanly and the file is too big to check within %.0f s. Stagewatch carried on "
                            "without the check.", QUICK_CHECK_BUDGET_S)
            elif problem:
                rec.close()
                raise _Damaged(problem)
        return rec
    except sqlite3.DatabaseError as exc:
        if not _is_damage(exc):
            raise
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        aside = path.with_name(f"{path.name}.corrupt-{stamp}")
        n = 1
        while aside.exists():
            aside = path.with_name(f"{path.name}.corrupt-{stamp}-{n}")
            n += 1
        for suffix in ("", "-wal", "-shm"):
            src = path.with_name(path.name + suffix)
            if src.exists():
                os.replace(src, aside.with_name(aside.name + suffix))
        log.error("The history database %s is damaged (%s). It was kept as %s and a new, empty one "
                  "was started. Earlier history is not shown until that file is recovered.",
                  path.name, type(exc).__name__, aside.name)
        rec = Recorder(path)
        rec.quarantined_as = aside.name
        return rec


def _held_buckets(rows, since: float, bucket: float, until: float, hold: float = AVG_HOLD_S) -> list[list[float]]:
    """[[ts, value], ...] per time bucket: the mean of the readings weighted by the time each one held.

    ``rows`` are (ts, value) in time order, a None value meaning "not available" (it ends the hold of the
    reading before it and counts for nothing itself). A reading holds until the next row (until ``until`` for
    the last), but for no more than ``hold``; the time past that is a gap and is not counted. A hold that
    crosses a bucket edge is split, so a flat minute stored as one row still counts in the busy bucket after
    it. A bucket gets a point only if a row of its own falls in it (an outage stays a gap); its time is the
    weighted mean of the start of each piece, so one row a second gives the plain mean of the row times."""
    acc: dict[int, list[float]] = {}     # bucket -> [weight, weight x ts, weight x value, own rows]
    prev_ts = prev_v = None

    def add(ts: float, v: float, nxt: float) -> None:
        end = min(nxt, ts + hold)
        if end <= ts:
            end = ts + 0.001
        b = int((ts - since) // bucket)
        a = ts
        own = 1
        while True:
            edge = since + (b + 1) * bucket
            if edge <= a:
                b += 1
                continue
            e = end if end <= edge else edge
            w = e - a
            slot = acc.get(b)
            if slot is None:
                slot = acc[b] = [0.0, 0.0, 0.0, 0]
            slot[0] += w
            slot[1] += a * w
            slot[2] += v * w
            slot[3] += own
            if e >= end:
                return
            a, b, own = e, b + 1, 0

    for ts, v in rows:
        if prev_ts is not None and prev_v is not None:
            add(prev_ts, prev_v, ts)
        prev_ts, prev_v = ts, v
    if prev_ts is not None and prev_v is not None:
        add(prev_ts, prev_v, max(until, prev_ts))
    return [[s[1] / s[0], s[2] / s[0]] for _, s in sorted(acc.items()) if s[3] and s[0] > 0]


class Recorder:
    quarantined_as: str | None = None   # set by open_recorder when a damaged database was set aside
    check_skipped = False               # set by open_recorder when the start-up check ran out of time

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        try:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=NORMAL")
            self._db.executescript(_SCHEMA)
            self._remove_torn_safety_copies()
            self._migrate()
        except BaseException:
            self._db.close()  # never leave the file held open (a rename aside would fail on Windows)
            raise
        self._pending: list[tuple[int, float, str, float | None]] = []
        self._last_written: dict[tuple[int, str], tuple[float, float | None]] = {}   # (show, entity) -> (ts, value)
        self._dropped = 0
        self._save_failed_since: float | None = None   # wall time of the first failed save in the current run of failures
        self.run_id: int | None = None
        self._last_heartbeat = 0.0
        self._last_checkpoint = time.monotonic()
        self._meta: dict[str, tuple] = {
            r[0]: tuple(r[1:]) for r in self._db.execute(
                "SELECT entity_id, device_id, kind, unit, name, device_name, area, doc FROM entity_meta")}
        self._closed = False
        self._load_current_show()

    def last_run_unclean(self) -> bool:
        row = self._db.execute("SELECT stopped FROM hub_runs ORDER BY id DESC LIMIT 1").fetchone()
        return row is not None and row[0] is None

    def quick_check(self, budget_s: float | None = None) -> str | None:
        """"" if SQLite's quick check passes, else a short description (no data values).  With a
        ``budget_s`` the check is abandoned when it runs over and ``None`` comes back (not checked)."""
        if budget_s is not None:
            deadline = time.monotonic() + budget_s
            self._db.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, QUICK_CHECK_STEP)
        try:
            rows = self._db.execute("PRAGMA quick_check(3)").fetchall()
        except sqlite3.OperationalError as exc:
            if budget_s is not None and "interrupted" in str(exc).lower():
                return None
            raise
        finally:
            if budget_s is not None:
                self._db.set_progress_handler(None, 0)
        if len(rows) == 1 and rows[0][0] == "ok":
            return ""
        return f"quick_check reported {len(rows)} problem(s)"

    # -------------------------------------------------------------- migration
    def _migrate(self) -> None:
        """Schema version lives in PRAGMA user_version. Add a step here
        whenever DB_SCHEMA_VERSION is bumped; never edit old steps."""
        version = self._db.execute("PRAGMA user_version").fetchone()[0]
        if version > DB_SCHEMA_VERSION:
            raise RuntimeError(f"Database schema {version} is newer than this build "
                               f"({DB_SCHEMA_VERSION}); upgrade Stagewatch. If you rolled Stagewatch back, "
                               "restore the database from the backup made before the update "
                               "(the updater's backups folder, or the .bak file next to the database)")
        # One safety copy before the first step this start takes (a v1 database goes through
        # v2 to v3 in one start and is copied once, as it was before any change).
        if 1 <= version < DB_SCHEMA_VERSION and self._holds_data() \
                and not updater_backup_covers(self.path, version=version):
            self._safety_copy()
        if version < 2:
            self._v1_to_v2()
            version = 2
        if version < 3:
            self._v2_to_v3()
            version = 3
        if version < 4:
            self._v3_to_v4()
            version = 4

    def _holds_data(self) -> bool:
        return bool(self._db.execute("SELECT EXISTS (SELECT 1 FROM shows)").fetchone()[0])

    def _remove_torn_safety_copies(self) -> None:
        """A safety copy interrupted by a kill or power cut stays a .tmp file: never a .bak."""
        for p in self.path.parent.glob(self.path.name + ".pre-v*.tmp*"):
            try:
                p.unlink()
                log.warning("Removed an unfinished safety copy of the database (%s)", p.name)
            except OSError:
                pass

    def _safety_copy(self) -> Path:
        """Consistent, integrity-checked copy of the database next to it, before it is upgraded
        (protects dev installs and the emulate folder, which no updater backup covers). Named for
        the version it is upgraded to (``.pre-v3.bak``). Written as .tmp and renamed only when
        complete; only the newest SAFETY_COPY_KEEP copies (of any version) are kept."""
        from ..backup import backup_db
        from ..updater_common import fsync_dir, replace_with_retry
        dst = self.path.with_name(self.path.name + SAFETY_COPY_SUFFIX)
        if dst.exists():  # an older copy (e.g. update, roll back, update again): keep both
            stamp = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())
            dst = self.path.with_name(f"{self.path.name}.pre-v{DB_SCHEMA_VERSION}-{stamp}.bak")
        tmp = dst.with_name(dst.name + ".tmp")
        began = time.monotonic()
        try:
            backup_db(self.path, tmp)  # online backup + PRAGMA integrity_check
            with open(tmp, "rb+") as f:
                os.fsync(f.fileno())
            replace_with_retry(tmp, dst)
            fsync_dir(dst.parent)
        except BaseException as e:
            for suffix in ("", "-journal", "-wal", "-shm"):
                try:
                    os.unlink(str(tmp) + suffix)
                except OSError:
                    pass
            log.error("Could not save a safety copy of the database before upgrading it (%s); "
                      "the database was not changed", type(e).__name__)
            raise
        log.info("Saved a safety copy of the database as %s before upgrading it (%.1f s)",
                 dst.name, time.monotonic() - began)
        self._prune_safety_copies(dst)
        return dst

    def _prune_safety_copies(self, newest: Path) -> None:
        copies = sorted(self.path.parent.glob(self.path.name + SAFETY_COPY_GLOB),
                        key=lambda p: (p == newest, p.stat().st_mtime), reverse=True)
        for old in copies[SAFETY_COPY_KEEP:]:
            try:
                old.unlink()
                log.info("Removed an older safety copy of the database (%s)", old.name)
            except OSError:
                pass

    def _v1_to_v2(self) -> None:
        """DB v2, in one transaction: on any error the database stays exactly at v1."""
        db = self._db
        began = time.monotonic()
        db.execute("BEGIN IMMEDIATE")
        try:
            for stmt in _V2_TABLES:
                db.execute(stmt)
            cols = {r[1] for r in db.execute("PRAGMA table_info(shows)")}
            for name, stmt in _V2_SHOW_COLUMNS:
                if name not in cols:
                    db.execute(stmt)
            self._v2_backfill()
            db.execute("PRAGMA user_version = 2")
            db.commit()
        except BaseException as e:
            db.rollback()
            log.error("Database upgrade to v2 failed (%s); the database was left unchanged",
                      type(e).__name__)
            raise
        log.info("Database upgraded to v2 (%.2f s)", time.monotonic() - began)

    def _v2_backfill(self) -> None:
        """Every existing show goes into one open event, "Event 1" (created at the first show)."""
        db = self._db
        if db.execute("SELECT EXISTS (SELECT 1 FROM shows WHERE event_id IS NULL)").fetchone()[0]:
            row = db.execute("SELECT id FROM events WHERE ended IS NULL ORDER BY id DESC LIMIT 1").fetchone()
            if row:
                event_id = row[0]
            else:
                event_id = db.execute(
                    "INSERT INTO events (name, created) VALUES ('Event 1', COALESCE((SELECT MIN(started) FROM shows), ?))",
                    (time.time(),)).lastrowid
            db.execute("UPDATE shows SET event_id = ? WHERE event_id IS NULL", (event_id,))

    def _v2_to_v3(self) -> None:
        """DB v3, in one transaction: on any error the database stays exactly at v2. Only ALTER
        ADD COLUMN (with defaults, so every existing marker is visible with no note and every
        schedule item uses its kind's default) and a new table: no existing row is rewritten."""
        db = self._db
        began = time.monotonic()
        db.execute("BEGIN IMMEDIATE")
        try:
            for table, name, stmt in _V3_COLUMNS:
                if name not in {r[1] for r in db.execute(f"PRAGMA table_info({table})")}:
                    db.execute(stmt)
            for stmt in _V3_TABLES:
                db.execute(stmt)
            db.execute("PRAGMA user_version = 3")
            db.commit()
        except BaseException as e:
            db.rollback()
            log.error("Database upgrade to v3 failed (%s); the database was left unchanged",
                      type(e).__name__)
            raise
        log.info("Database upgraded to v3 (%.2f s)", time.monotonic() - began)

    def _v3_to_v4(self) -> None:
        """DB v4, in one transaction: on any error the database stays exactly at v3. One nullable
        column and a new table: no existing row is rewritten."""
        db = self._db
        began = time.monotonic()
        db.execute("BEGIN IMMEDIATE")
        try:
            for table, name, stmt in _V4_COLUMNS:
                if name not in {r[1] for r in db.execute(f"PRAGMA table_info({table})")}:
                    db.execute(stmt)
            for stmt in _V4_TABLES:
                db.execute(stmt)
            db.execute("PRAGMA user_version = 4")
            db.commit()
        except BaseException as e:
            db.rollback()
            log.error("Database upgrade to v4 failed (%s); the database was left unchanged",
                      type(e).__name__)
            raise
        log.info("Database upgraded to v4 (%.2f s)", time.monotonic() - began)

    # ----------------------------------------------------------------- events
    def _open_event(self) -> int:
        """The one open event; creates one if there is none (fresh database). No commit."""
        row = self._db.execute("SELECT id FROM events WHERE ended IS NULL ORDER BY id DESC LIMIT 1").fetchone()
        if row:
            return row[0]
        n = self._db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        return self._db.execute("INSERT INTO events (name, created) VALUES (?, ?)",
                                (f"Event {n + 1}", time.time())).lastrowid

    def current_event(self) -> dict:
        row = self._db.execute("SELECT id, name, created FROM events WHERE id = ?", (self.event_id,)).fetchone()
        return {"id": row[0], "name": row[1], "created": row[2]}

    def events(self) -> list[dict]:
        rows = self._db.execute("SELECT id, name, created, ended FROM events ORDER BY id DESC").fetchall()
        return [{"id": r[0], "name": r[1], "created": r[2], "ended": r[3]} for r in rows]

    def event_branding(self, event_id: int) -> dict | None:
        """The event's logo display options, or None for an unknown event."""
        row = self._db.execute("SELECT id, name, logo_on_dark, logo_show_on_admin, logo_show_on_index, created "
                               "FROM events WHERE id = ?", (event_id,)).fetchone()
        if row is None:
            return None
        return {"id": row[0], "name": row[1], "on_dark": row[2],
                "show_on_admin": bool(row[3]), "show_on_index": bool(row[4]), "created": row[5]}

    def set_event_branding(self, event_id: int, on_dark: str, show_on_admin: bool,
                           show_on_index: bool) -> None:
        self._db.execute("UPDATE events SET logo_on_dark = ?, logo_show_on_admin = ?, logo_show_on_index = ? "
                         "WHERE id = ?", (on_dark, int(show_on_admin), int(show_on_index), event_id))
        self._db.commit()

    def rename_event(self, name: str) -> dict:
        name = clean_name(name, "event name")
        self._db.execute("UPDATE events SET name = ? WHERE id = ?", (name, self.event_id))
        self._db.commit()
        self.event_name = name
        return self.current_event()

    # ------------------------------------------------------------------ shows
    def _load_current_show(self) -> None:
        row = self._db.execute(
            "SELECT s.id, s.name, s.started, s.day, e.id, e.name FROM shows s "
            "JOIN events e ON e.id = s.event_id "
            "WHERE s.ended IS NULL AND e.ended IS NULL ORDER BY s.id DESC LIMIT 1").fetchone()
        if row is None:
            self._db.execute("UPDATE shows SET ended = ? WHERE ended IS NULL", (time.time(),))
            self._insert_show("First show")
            self._db.commit()
            return self._load_current_show()
        (self.show_id, self.show_name, self.show_started, self.show_day,
         self.event_id, self.event_name) = row

    def _insert_show(self, name: str, day: str | None = None) -> int:
        """Insert a show into the open event (created if needed). The caller commits."""
        event_id = self._open_event()
        return self._db.execute("INSERT INTO shows (name, started, event_id, day) VALUES (?, ?, ?, ?)",
                                (name, time.time(), event_id, day)).lastrowid

    def start_show(self, name: str, *, new_event_name: str | None = None, day: str | None = None) -> dict:
        """Close the current show and start the next one: the next day of the current event, or
        (``new_event_name``) the first day of a new event, which closes the current event."""
        name = clean_name(name, "show name")
        day = valid_day(day)
        if new_event_name is not None:
            new_event_name = clean_name(new_event_name, "event name")
        self.flush()
        now = time.time()
        try:
            self._db.execute("UPDATE shows SET ended = ? WHERE ended IS NULL", (now,))
            if new_event_name is not None:
                self._db.execute("UPDATE events SET ended = ? WHERE ended IS NULL", (now,))
                self._db.execute("INSERT INTO events (name, created) VALUES (?, ?)", (new_event_name, now))
            self._insert_show(name, day)
            self._db.commit()
        except BaseException:
            self._db.rollback()
            raise
        self._load_current_show()
        return self.current_show()

    def rename_show(self, name: str) -> dict:
        name = clean_name(name, "show name")
        self._db.execute("UPDATE shows SET name = ? WHERE id = ?", (name, self.show_id))
        self._db.commit()
        self.show_name = name
        return self.current_show()

    def set_show_day(self, day: str | None) -> dict:
        day = valid_day(day)
        self._db.execute("UPDATE shows SET day = ? WHERE id = ?", (day, self.show_id))
        self._db.commit()
        self.show_day = day
        return self.current_show()

    def current_show(self) -> dict:
        return {"id": self.show_id, "name": self.show_name, "started": self.show_started,
                "event_id": self.event_id, "event_name": self.event_name, "day": self.show_day}

    def shows(self) -> list[dict]:
        rows = self._db.execute(
            "SELECT id, name, started, ended, event_id, day FROM shows ORDER BY id DESC").fetchall()
        return [{"id": r[0], "name": r[1], "started": r[2], "ended": r[3], "event_id": r[4], "day": r[5]}
                for r in rows]

    # ----------------------------------------------------------------- states
    def record_state(self, entity_id: str, value: float | None, ts: float) -> None:
        """Queue one reading. A changed value is written at once (calculated site.* values at most every
        SITE_MIN_INTERVAL_S); an unchanged one only as a heartbeat every UNCHANGED_HEARTBEAT_S. A clock
        step back always writes. Nothing is invented: the rows left out repeat the row before them."""
        key = (self.show_id, entity_id)
        last = self._last_written.get(key)
        if last is not None and ts >= last[0]:
            age = ts - last[0]
            if value == last[1]:
                if age < UNCHANGED_HEARTBEAT_S:
                    return
            elif entity_id.startswith("site.") and age < SITE_MIN_INTERVAL_S:
                return
        self._last_written[key] = (ts, value)
        self._pending.append((self.show_id, ts, entity_id, value))

    # ------------------------------------------------------- sound level limits
    # spl_limit_revisions: every save is a new row (kept for audit). show_id NULL = the event's
    # default; a row with doc "null" for a show clears that show's override (back to the default).
    def spl_limits_save(self, event_id: int, show_id: int | None, doc: str | None, entered_by: str,
                        change_note: str, copied_from_event: int | None = None) -> int:
        rev = (self._db.execute("SELECT MAX(rev) FROM spl_limit_revisions WHERE event_id = ?",
                                (event_id,)).fetchone()[0] or 0) + 1
        self._db.execute(
            "INSERT INTO spl_limit_revisions (event_id, show_id, rev, saved_at, entered_by, change_note, "
            "copied_from_event, doc) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (event_id, show_id, rev, time.time(), entered_by, change_note, copied_from_event,
             doc if doc is not None else "null"))
        self._db.commit()
        return rev

    def _spl_latest(self, event_id: int, show_id: int | None) -> tuple | None:
        where = "show_id IS NULL" if show_id is None else "show_id = ?"
        args = (event_id,) if show_id is None else (event_id, show_id)
        return self._db.execute(
            "SELECT rev, saved_at, entered_by, change_note, copied_from_event, doc FROM spl_limit_revisions "
            f"WHERE event_id = ? AND {where} ORDER BY rev DESC LIMIT 1", args).fetchone()

    def spl_limits_effective(self, event_id: int, show_id: int | None) -> dict | None:
        """The set in force for the show: its latest override, else the event's latest default.
        None when neither has a set."""
        import json
        for scope, sid in (("show", show_id), ("event", None)):
            if scope == "show" and show_id is None:
                continue
            row = self._spl_latest(event_id, sid)
            if row is None:
                continue
            doc = json.loads(row[5]) if row[5] else None
            if doc is None:
                if scope == "show":
                    continue   # override cleared: fall back to the event default
                return None
            return {"scope": scope, "rev": row[0], "saved_at": row[1], "entered_by": row[2],
                    "change_note": row[3], "copied_from_event": row[4], "set": doc}
        return None

    def spl_limits_override_active(self, event_id: int, show_id: int) -> bool:
        row = self._spl_latest(event_id, show_id)
        return row is not None and row[5] not in (None, "null")

    def spl_limits_revisions(self, event_id: int, limit: int = 50) -> list[dict]:
        rows = self._db.execute(
            "SELECT rev, show_id, saved_at, entered_by, change_note, copied_from_event, doc = 'null' "
            "FROM spl_limit_revisions WHERE event_id = ? ORDER BY rev DESC LIMIT ?", (event_id, limit)).fetchall()
        return [{"rev": r[0], "show_id": r[1], "saved_at": r[2], "entered_by": r[3], "change_note": r[4],
                 "copied_from_event": r[5], "cleared": bool(r[6])} for r in rows]

    def event_exists(self, event_id: int) -> bool:
        return self._db.execute("SELECT 1 FROM events WHERE id = ?", (event_id,)).fetchone() is not None

    def flush(self) -> None:
        """Write buffered readings (and, every 30 s, the run heartbeat) in one commit.  If the
        write fails (e.g. "database is locked") the rows are kept for the next flush, up to
        MAX_PENDING_ROWS; only the oldest beyond that are dropped, and that is logged."""
        if self._closed:
            return
        now = time.time()
        rows, self._pending = self._pending, []
        heartbeat = self.run_id is not None and now - self._last_heartbeat >= HEARTBEAT_S
        if rows or heartbeat:
            try:
                if rows:
                    self._db.executemany(
                        "INSERT INTO states (show_id, ts, entity_id, value) VALUES (?, ?, ?, ?)", rows)
                if heartbeat:
                    self._db.execute("UPDATE hub_runs SET last_seen = ? WHERE id = ?", (now, self.run_id))
                self._db.commit()
            except sqlite3.Error as e:
                try:
                    self._db.rollback()
                except sqlite3.Error:
                    pass
                if self._save_failed_since is None:
                    self._save_failed_since = now
                if not isinstance(e, sqlite3.OperationalError):
                    # Not a busy/locked/disk condition that may pass: retrying the same batch would
                    # block all later history, so drop it (logged without values).
                    self._dropped += len(rows)
                    log.error("Could not save readings (%s); %d readings were dropped",
                              type(e).__name__, len(rows))
                    return
                self._pending = rows + self._pending
                over = len(self._pending) - MAX_PENDING_ROWS
                if over > 0:
                    del self._pending[:over]
                    self._dropped += over
                log.error("Could not save readings (%s); keeping %d to retry%s", type(e).__name__,
                          len(self._pending), f", {self._dropped} oldest dropped so far" if over > 0 else "")
                return
            self._save_failed_since = None      # a commit went through: saving works
            if heartbeat:
                self._last_heartbeat = now
        if time.monotonic() - self._last_checkpoint >= CHECKPOINT_S:
            self.checkpoint()

    def save_failing_for(self, now: float | None = None) -> float:
        """Seconds the history has been failing to save (0 while it saves). Whatever the free space is."""
        since = self._save_failed_since
        return 0.0 if since is None else max(0.0, (time.time() if now is None else now) - since)

    def checkpoint(self) -> None:
        """Sync the history to disk (a WAL checkpoint), so a power cut loses at most about a minute."""
        self._last_checkpoint = time.monotonic()
        try:
            self._db.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
        except sqlite3.Error as e:
            log.warning("Could not sync the history to disk (%s)", type(e).__name__)

    _RAW_SQL = ("SELECT ts, value FROM states WHERE show_id IN (SELECT id FROM shows WHERE ended IS NULL OR ended >= ?) "
                "AND entity_id = ? AND ts >= ? AND ts <= ? AND value IS NOT NULL ORDER BY ts, rowid")

    def raw_states(self, entity_id: str, since: float, until: float) -> list[tuple[float, float]]:
        """Every recorded reading of one entity between two times, oldest first, across all shows:
        [(ts, value), ...], exactly as recorded (no averaging). "Not available" records are left out.
        Read only: it never changes the history.

        The shows that can hold readings in the range are named, so the (show, entity, time) index is used. Asked
        by entity and time alone SQLite reads the whole states table: seconds on a show-day sized history, on the
        event loop, once per calculated figure after every restart (the freeze of 19 October 2026)."""
        self.flush()
        rows = self._db.execute(self._RAW_SQL, (since - RAW_SHOW_SLACK_S, entity_id, since, until)).fetchall()
        return [(r[0], r[1]) for r in rows]

    def count_raw_states(self, entity_id: str, since: float, until: float, limit: int) -> int:
        """How many readings raw_states would give, counted up to ``limit`` (cheap: the index only)."""
        self.flush()
        return self._db.execute(
            "SELECT COUNT(*) FROM (SELECT 1 FROM states WHERE show_id IN (SELECT id FROM shows WHERE ended IS NULL OR ended >= ?) "
            "AND entity_id = ? AND ts >= ? AND ts <= ? AND value IS NOT NULL LIMIT ?)",
            (since - RAW_SHOW_SLACK_S, entity_id, since, until, limit)).fetchone()[0]

    def raw_states_threaded(self, entity_id: str, since: float, until: float) -> list[tuple[float, float]]:
        """raw_states for a worker thread: its own read-only connection, so the hub's connection is never
        shared and nothing is written. Only what was already committed is seen (the caller flushed first)."""
        ro = sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            return [(r[0], r[1]) for r in ro.execute(self._RAW_SQL, (since - RAW_SHOW_SLACK_S, entity_id, since, until))]
        finally:
            ro.close()

    def trend_threaded(self, entity_ids: list[str], since: float, until: float, max_points: int) -> dict[str, list[list[float]]]:
        """Small trend lines for a worker thread: per entity [[ts, value], ...] averaged into at most
        ``max_points`` buckets, across every show that overlaps the window (a restart does not cut it). Own
        read-only connection; one indexed (show, entity, ts) query per entity; only what was recorded, so an
        outage stays a gap. The caller flushes first and caps the number of entities and the window."""
        bucket = max((until - since) / max(max_points, 1), 0.001)
        ro = sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            shows = [r[0] for r in ro.execute("SELECT id FROM shows WHERE started <= ? AND (ended IS NULL OR ended >= ?)", (until, since))]
            if not shows:
                return {e: [] for e in entity_ids}
            marks = ",".join("?" * len(shows))
            out: dict[str, list[list[float]]] = {}
            for entity_id in entity_ids:
                cur = ro.execute(
                    f"SELECT ts, value FROM states WHERE show_id IN ({marks}) AND entity_id = ? AND ts >= ? AND ts <= ? "
                    "ORDER BY ts, rowid", (*shows, entity_id, since, until))
                out[entity_id] = _held_buckets(cur, since, bucket, until)
            return out
        finally:
            ro.close()

    def history(self, entity_ids: list[str], since: float, until: float | None = None,
                max_points: int = 600, show_id: int | None = None, *, _db=None) -> dict[str, list[list[float]]]:
        """Per-entity [[ts, value], ...], averaged into at most max_points
        time buckets so a 12-hour show still draws quickly on a tablet. The mean of a bucket is weighted by the
        time each stored reading held (``_held_buckets``), not by the number of rows, because a steady value is
        stored once a minute and a changing one every second.

        Sound levels from measurement software are never averaged: each bucket gives the last
        recorded reading in it, with that reading's own time (``_last_in_buckets``)."""
        db = _db if _db is not None else self._db
        if _db is None:
            self.flush()
        until = until if until is not None else time.time()
        show_id = show_id if show_id is not None else self.show_id
        bucket = max((until - since) / max(max_points, 1), 0.001)
        out: dict[str, list[list[float]]] = {}
        for entity_id in entity_ids:
            if self._is_sound_level(entity_id):
                out[entity_id] = self._last_in_buckets(entity_id, since, until, bucket, show_id, db)
                continue
            cur = db.execute(
                "SELECT ts, value FROM states WHERE show_id = ? AND entity_id = ? AND ts >= ? AND ts <= ? "
                "ORDER BY ts, rowid", (show_id, entity_id, since, until))
            out[entity_id] = _held_buckets(cur, since, bucket, until)
        return out

    def history_threaded(self, entity_ids: list[str], since: float, until: float | None = None,
                         max_points: int = 600) -> dict[str, list[list[float]]]:
        """``history`` for a worker thread (the web handler): its own read-only connection, so the hub's
        connection is never shared and nothing is written. The caller flushes first (``flush`` writes, so
        it stays on the hub's thread)."""
        ro = sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            return self.history(entity_ids, since, until, max_points, _db=ro)
        finally:
            ro.close()

    def _is_sound_level(self, entity_id: str) -> bool:
        meta = self._meta.get(entity_id)
        return meta is not None and meta[1] == "sound_level"

    def _last_in_buckets(self, entity_id: str, since: float, until: float, bucket: float,
                         show_id: int, db=None) -> list[list[float]]:
        """[[ts, value], ...]: the last recorded reading of each time bucket, untouched (no
        averaging, no rounding). "Not available" records are skipped and a bucket with no real
        reading adds no point, so an outage stays a gap."""
        rows = (db or self._db).execute(
            "SELECT s.ts, s.value FROM states s JOIN ("
            "  SELECT MAX(rowid) AS r FROM states WHERE show_id = ? AND entity_id = ? AND ts >= ? AND ts <= ? "
            "  AND value IS NOT NULL GROUP BY CAST((ts - ?) / ? AS INTEGER)) last ON s.rowid = last.r "
            "ORDER BY s.ts",
            (show_id, entity_id, since, until, since, bucket)).fetchall()
        return [[r[0], r[1]] for r in rows]

    def series(self, entity_id: str, since: float, until: float | None = None,
               bucket_s: float = 60.0) -> list[tuple[float, float]]:
        """Read-only: [(ts, value)] for one entity across every show that overlaps
        ``since..until``, averaged into ``bucket_s`` buckets (``history()`` is per show, so a
        "Next day" or a restart would cut it). Uses the (show_id, entity_id, ts) index.
        Only what was recorded: gaps stay gaps."""
        self.flush()
        until = until if until is not None else time.time()
        since = max(since, until - 24 * 3600.0)     # one call never reads more than a day
        out: list[tuple[float, float]] = []
        for show in self.shows():
            if show["started"] > until or (show["ended"] is not None and show["ended"] < since):
                continue
            cur = self._db.execute(
                "SELECT ts, value FROM states WHERE show_id = ? AND entity_id = ? AND ts >= ? AND ts <= ? "
                "ORDER BY ts, rowid", (show["id"], entity_id, since, until))
            out += [(t, v) for t, v in _held_buckets(cur, 0.0, bucket_s, until)]
        out.sort()
        return out

    def extremes(self, entity_id: str, since: float, until: float) -> dict | None:
        """Read-only: {"low": [ts, value], "high": [ts, value]} over the readings recorded in
        ``since..until`` across every show that overlaps it, or None when there are none. Only
        what was recorded: a gap stays a gap."""
        self.flush()
        low = high = None
        for show in self.shows():
            if show["started"] > until or (show["ended"] is not None and show["ended"] < since):
                continue
            for order, cur in (("ASC", low), ("DESC", high)):
                row = self._db.execute(
                    "SELECT ts, value FROM states WHERE show_id = ? AND entity_id = ? AND ts >= ? AND ts <= ? "
                    f"AND value IS NOT NULL ORDER BY value {order}, ts LIMIT 1",
                    (show["id"], entity_id, since, until)).fetchone()
                if row is None:
                    continue
                better = cur is None or (row[1] < cur[1] if order == "ASC" else row[1] > cur[1])
                if better:
                    if order == "ASC":
                        low = [row[0], row[1]]
                    else:
                        high = [row[0], row[1]]
        return {"low": low, "high": high} if low is not None else None

    def extremes_threaded(self, entity_ids: list[str], since: float, until: float) -> dict[str, dict | None]:
        """``extremes`` for several entities, for a worker thread: its own read-only connection, no flush
        (readings still waiting to be written are picked up on the next call), one indexed query per
        show and entity and direction. None for an entity with no readings."""
        ro = sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            shows = ro.execute("SELECT id FROM shows WHERE started <= ? AND (ended IS NULL OR ended >= ?)",
                               (until, since)).fetchall()
            out: dict[str, dict | None] = {}
            for entity_id in entity_ids:
                low = high = None
                for (show_id,) in shows:
                    for order in ("ASC", "DESC"):
                        row = ro.execute(
                            "SELECT ts, value FROM states WHERE show_id = ? AND entity_id = ? AND ts >= ? AND ts <= ? "
                            f"AND value IS NOT NULL ORDER BY value {order}, ts LIMIT 1",
                            (show_id, entity_id, since, until)).fetchone()
                        if row is None:
                            continue
                        if order == "ASC" and (low is None or row[1] < low[1]):
                            low = [row[0], row[1]]
                        elif order == "DESC" and (high is None or row[1] > high[1]):
                            high = [row[0], row[1]]
                out[entity_id] = {"low": low, "high": high} if low is not None else None
            return out
        finally:
            ro.close()

    def value_at(self, entity_id: str, ts: float, max_age_s: float = 600.0) -> float | None:
        """Last recorded value of entity_id at or before ts (current show)."""
        return self.value_near(entity_id, ts, self.show_id, before_s=max_age_s, after_s=0.0)

    def value_near(self, entity_id: str, ts: float, show_id: int | None = None,
                   before_s: float = 600.0, after_s: float = 120.0) -> float | None:
        """The recorded value of entity_id nearest in the past to ts, within one show: the last
        reading at or before ts and no more than ``before_s`` older; failing that, the first
        reading after ts within ``after_s``. None if there is neither (nothing is guessed).
        Read only; "not available" records are ignored."""
        self.flush()
        show_id = show_id if show_id is not None else self.show_id
        row = self._db.execute(
            "SELECT value FROM states WHERE show_id = ? AND entity_id = ? AND ts <= ? "
            "AND ts >= ? AND value IS NOT NULL ORDER BY ts DESC LIMIT 1",
            (show_id, entity_id, ts, ts - before_s),
        ).fetchone()
        if row is None and after_s > 0:
            row = self._db.execute(
                "SELECT value FROM states WHERE show_id = ? AND entity_id = ? AND ts > ? "
                "AND ts <= ? AND value IS NOT NULL ORDER BY ts ASC LIMIT 1",
                (show_id, entity_id, ts, ts + after_s),
            ).fetchone()
        return row[0] if row else None

    # ---------------------------------------------------------------- markers
    _MARKER_COLS = "id, ts, label, source, hidden, note"

    @staticmethod
    def _marker(row) -> Marker:
        return Marker(row[0], row[1], row[2], row[3], bool(row[4]), row[5] or "")

    def add_marker(self, label: str, source: str, ts: float | None = None, note: str = "") -> Marker:
        ts = ts if ts is not None else time.time()
        cur = self._db.execute(
            "INSERT INTO markers (show_id, ts, label, source, note) VALUES (?, ?, ?, ?, ?)",
            (self.show_id, ts, label, source, note))
        self._db.commit()
        return Marker(cur.lastrowid, ts, label, source, False, note)

    def markers(self, show_id: int | None = None) -> list[Marker]:
        """Every marker of the show, hidden ones included (they carry ``hidden``)."""
        show_id = show_id if show_id is not None else self.show_id
        rows = self._db.execute(
            f"SELECT {self._MARKER_COLS} FROM markers WHERE show_id = ? ORDER BY ts",
            (show_id,)).fetchall()
        return [self._marker(r) for r in rows]

    def marker(self, marker_id: int, show_id: int | None = None) -> Marker | None:
        """A marker by id; with ``show_id``, only if it belongs to that show."""
        sql = f"SELECT {self._MARKER_COLS} FROM markers WHERE id = ?"
        args: tuple = (marker_id,)
        if show_id is not None:
            sql += " AND show_id = ?"
            args += (show_id,)
        row = self._db.execute(sql, args).fetchone()
        return self._marker(row) if row else None

    def update_marker(self, marker_id: int, *, note: str | None = None, hidden: bool | None = None,
                      show_id: int | None = None) -> Marker | None:
        """Set a marker's note and/or hidden flag. None if there is no such marker (in
        ``show_id``, when given)."""
        if self.marker(marker_id, show_id) is None:
            return None
        sets, args = [], []
        if note is not None:
            sets.append("note = ?")
            args.append(note)
        if hidden is not None:
            sets.append("hidden = ?")
            args.append(1 if hidden else 0)
        if sets:
            self._db.execute(f"UPDATE markers SET {', '.join(sets)} WHERE id = ?", (*args, marker_id))
            self._db.commit()
        return self.marker(marker_id)

    def delete_marker(self, marker_id: int) -> bool:
        cur = self._db.execute("DELETE FROM markers WHERE id = ?", (marker_id,))
        self._db.execute("UPDATE schedule_marks SET marker_id = NULL WHERE marker_id = ?", (marker_id,))
        self._db.commit()
        return cur.rowcount > 0

    # --------------------------------------------------------------- schedule
    _SCHEDULE_COLS = ("id, sort, stage, kind, title, planned_start, planned_end, setlist, updated, marker, "
                      "action")

    def schedule_items(self, show_id: int | None = None) -> list[dict]:
        """A show's schedule rows (planned times only), ordered by start. ``marker`` is the stored
        setting: None (the kind's default), 0 or 1."""
        show_id = show_id if show_id is not None else self.show_id
        rows = self._db.execute(
            f"SELECT {self._SCHEDULE_COLS} FROM schedule_items WHERE show_id = ? "
            "ORDER BY planned_start, sort, id", (show_id,)).fetchall()
        return [{"id": r[0], "sort": r[1], "stage": r[2], "kind": r[3], "title": r[4],
                 "planned_start": r[5], "planned_end": r[6], "setlist": r[7], "updated": r[8],
                 "marker": None if r[9] is None else int(bool(r[9])),
                 "action": _action_doc(r[10])} for r in rows]

    def replace_schedule(self, show_id: int, rows: list[dict], now: float | None = None) -> None:
        """Replace a show's whole schedule in one transaction (all or nothing). A row keeps its
        ``id`` only if that id already belongs to this show's schedule; others get a new id.
        ``now`` is stored as every row's ``updated`` (the schedule's revision comes from it)."""
        now = time.time() if now is None else now
        db = self._db
        try:
            own = {r[0] for r in db.execute("SELECT id FROM schedule_items WHERE show_id = ?", (show_id,))}
            db.execute("DELETE FROM schedule_items WHERE show_id = ?", (show_id,))
            used: set[int] = set()
            for i, r in enumerate(rows):
                rid = r.get("id")
                keep = isinstance(rid, int) and rid in own and rid not in used
                if keep:
                    used.add(rid)
                marker = r.get("marker")
                db.execute(
                    "INSERT INTO schedule_items (id, show_id, sort, stage, kind, title, planned_start, "
                    "planned_end, setlist, updated, marker, action) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (rid if keep else None, show_id, int(r.get("sort", i)), r["stage"], r["kind"], r["title"],
                     float(r["planned_start"]),
                     None if r.get("planned_end") is None else float(r["planned_end"]), r["setlist"], now,
                     None if marker is None else int(bool(marker)),
                     json.dumps(r["action"], separators=(",", ":")) if r.get("action") else None))
            db.commit()
        except BaseException:
            db.rollback()
            raise

    def set_schedule_times(self, show_id: int, changes: list[tuple[int, float, float | None]],
                           now: float | None = None) -> None:
        """Move items (id, planned_start, planned_end) of one show, in one transaction."""
        now = time.time() if now is None else now
        try:
            self._db.executemany(
                "UPDATE schedule_items SET planned_start = ?, planned_end = ?, updated = ? "
                "WHERE id = ? AND show_id = ?",
                [(s, e, now, i, show_id) for i, s, e in changes])
            self._db.commit()
        except BaseException:
            self._db.rollback()
            raise

    # ------------------------------------------------------- schedule moments
    def schedule_marks(self, show_id: int) -> set[tuple[int, str]]:
        """(item_id, edge) of every schedule moment of the show already settled."""
        return {(r[0], r[1]) for r in self._db.execute(
            "SELECT item_id, edge FROM schedule_marks WHERE show_id = ?", (show_id,))}

    def settle_schedule_moment(self, item_id: int, edge: str, ts: float, label: str | None,
                               source: str = "schedule", now: float | None = None) -> Marker | None:
        """Settle one moment of the current show, once ever, in one transaction: with ``label``
        add a marker at ``ts`` (unless the show already has an identical one from the same source,
        e.g. after the item was deleted and typed in again); without, only record it as settled.
        Returns the new marker, or None when nothing was added."""
        now = time.time() if now is None else now
        db = self._db
        try:
            if db.execute("SELECT 1 FROM schedule_marks WHERE show_id = ? AND item_id = ? AND edge = ?",
                          (self.show_id, item_id, edge)).fetchone():
                return None
            marker = None
            marker_id = None
            if label is not None:
                same = db.execute("SELECT id FROM markers WHERE show_id = ? AND source = ? AND ts = ? "
                                  "AND label = ? LIMIT 1", (self.show_id, source, ts, label)).fetchone()
                if same:
                    marker_id = same[0]
                else:
                    marker_id = db.execute(
                        "INSERT INTO markers (show_id, ts, label, source) VALUES (?, ?, ?, ?)",
                        (self.show_id, ts, label, source)).lastrowid
                    marker = Marker(marker_id, ts, label, source)
            db.execute("INSERT INTO schedule_marks (show_id, item_id, edge, ts, marker_id, settled) "
                       "VALUES (?, ?, ?, ?, ?, ?)", (self.show_id, item_id, edge, ts, marker_id, now))
            db.commit()
            return marker
        except BaseException:
            db.rollback()
            raise

    # ----------------------------------------------------------- action log
    def action_run_keys(self, show_id: int) -> dict[tuple[str, str], tuple[float, str]]:
        """(item ref, phase) -> (due, status) of every schedule run of the show."""
        return {(r[0], r[1]): (r[2], r[3]) for r in self._db.execute(
            "SELECT ref, phase, due, status FROM action_runs WHERE show_id = ? AND source = 'schedule'",
            (show_id,))}

    def add_action_run(self, source: str, ref: str, phase: str, due: float, status: str, *,
                       fired: float | None = None, label: str = "", target: str = "", address: str = "",
                       detail: str = "", who: str = "") -> bool:
        """Log one run. A schedule run is written once ever per (show, item, phase): returns False
        (and writes nothing) when that run already exists."""
        try:
            self._db.execute(
                "INSERT INTO action_runs (show_id, source, ref, phase, due, fired, status, label, target, "
                "address, detail, who) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (self.show_id, source, ref, phase, due, fired, status, label[:120], target[:40],
                 address[:200], detail[:200], who[:20]))
            self._db.commit()
            return True
        except sqlite3.IntegrityError:
            self._db.rollback()
            return False

    def reset_action_run(self, ref: str, phase: str) -> None:
        """Forget an unfired schedule run (its row was moved to a later time)."""
        self._db.execute("DELETE FROM action_runs WHERE show_id = ? AND source = 'schedule' AND ref = ? "
                         "AND phase = ? AND status != 'sent'", (self.show_id, ref, phase))
        self._db.commit()

    def action_log(self, limit: int = 200) -> list[dict]:
        rows = self._db.execute(
            "SELECT id, source, ref, phase, due, fired, status, label, target, address, detail, who "
            "FROM action_runs WHERE show_id = ? ORDER BY id DESC LIMIT ?", (self.show_id, limit)).fetchall()
        keys = ("id", "source", "ref", "phase", "due", "fired", "status", "label", "target", "address",
                "detail", "who")
        return [dict(zip(keys, r)) for r in rows]

    # ------------------------------------------------------------------ alarms
    def log_alarm(self, alarm_id: str, event: str, level: int, message: str, ts: float | None = None) -> None:
        self._db.execute(
            "INSERT INTO alarm_log (show_id, ts, alarm_id, event, level, message) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (self.show_id, time.time() if ts is None else ts, alarm_id, event, level, message))
        self._db.commit()

    def alarm_log(self, limit: int = 200) -> list[dict]:
        rows = self._db.execute(
            "SELECT ts, alarm_id, event, level, message FROM alarm_log WHERE show_id = ? "
            "ORDER BY id DESC LIMIT ?", (self.show_id, limit)).fetchall()
        return [{"ts": r[0], "alarm_id": r[1], "event": r[2], "level": r[3], "message": r[4]}
                for r in rows]

    # ------------------------------------------------- imported vendor logs
    # Rows land in device_log with proto 'vendor_log' and an import_id; their markers carry the source
    # 'import:<import_id>'. Both are removed together by undo_vendor_import.
    def vendor_log_keys(self, show_id: int, source_prefix: str) -> set[tuple[str, int]]:
        """(message, original time in ms) of the imported rows already in the show from this kind of
        file, so importing the same entries again can skip them."""
        rows = self._db.execute(
            "SELECT msg, device_ts FROM device_log WHERE show_id = ? AND proto = 'vendor_log' "
            "AND source LIKE ? ESCAPE '\\'", (show_id, source_prefix.replace("\\", "\\\\")
                                              .replace("%", "\\%").replace("_", "\\_") + "%")).fetchall()
        return {(r[0], round(r[1] * 1000)) for r in rows if r[1] is not None}

    def add_vendor_import(self, show_id: int, import_id: str, source: str, rows: list[tuple],
                          markers: list[tuple[float, str, str]]) -> None:
        """Write one import in a single transaction: all of it or none of it. ``rows`` are
        (ts, device_ts, severity, app, msg, doc_json); ``markers`` are (ts, label, note)."""
        try:
            self._db.executemany(
                "INSERT INTO device_log (show_id, ts, proto, source, src_ip, severity, device_ts, app, msg, "
                "doc, import_id) VALUES (?, ?, 'vendor_log', ?, '', ?, ?, ?, ?, ?, ?)",
                [(show_id, ts, source, sev, dts, app, msg, doc, import_id)
                 for ts, dts, sev, app, msg, doc in rows])
            self._db.executemany(
                "INSERT INTO markers (show_id, ts, label, source, note) VALUES (?, ?, ?, ?, ?)",
                [(show_id, ts, label, f"import:{import_id}", note) for ts, label, note in markers])
            self._db.commit()
        except sqlite3.Error:
            self._db.rollback()
            raise

    def vendor_imports(self, show_id: int) -> list[dict]:
        """The imports in a show, newest first: id, source, how many rows and markers, and the span."""
        rows = self._db.execute(
            "SELECT import_id, MIN(source), COUNT(*), MIN(ts), MAX(ts) FROM device_log "
            "WHERE show_id = ? AND import_id IS NOT NULL GROUP BY import_id ORDER BY MAX(id) DESC",
            (show_id,)).fetchall()
        out = []
        for r in rows:
            n = self._db.execute("SELECT COUNT(*) FROM markers WHERE show_id = ? AND source = ?",
                                 (show_id, f"import:{r[0]}")).fetchone()[0]
            out.append({"import_id": r[0], "source": r[1], "rows": r[2], "markers": n,
                        "first": r[3], "last": r[4]})
        return out

    def undo_vendor_import(self, show_id: int, import_id: str) -> dict | None:
        """Remove one import's rows and markers. None if the show has no such import."""
        try:
            rows = self._db.execute("DELETE FROM device_log WHERE show_id = ? AND import_id = ?",
                                    (show_id, import_id)).rowcount
            if not rows:
                self._db.rollback()
                return None
            ids = [r[0] for r in self._db.execute(
                "SELECT id FROM markers WHERE show_id = ? AND source = ?", (show_id, f"import:{import_id}"))]
            for marker_id in ids:
                self._db.execute("UPDATE schedule_marks SET marker_id = NULL WHERE marker_id = ?", (marker_id,))
            self._db.execute("DELETE FROM markers WHERE show_id = ? AND source = ?",
                             (show_id, f"import:{import_id}"))
            self._db.commit()
            return {"rows": rows, "markers": len(ids)}
        except sqlite3.Error:
            self._db.rollback()
            raise

    # ------------------------------------------------- device error readers
    def device_alarm_events(self, show_id: int) -> list[tuple]:
        """The show's device alarm lines (raise, change, clear, ack) in the order they happened:
        (ts, alarm_id, event, level, message). Only ``device:<id>`` alarms: a device going offline or
        faulting. Threshold and software lines are not device errors and are left out."""
        return self._db.execute(
            "SELECT ts, alarm_id, event, level, message FROM alarm_log WHERE show_id = ? "
            "AND alarm_id LIKE 'device:%' ORDER BY id", (show_id,)).fetchall()

    def vendor_log_rows(self, show_id: int, source_prefix: str) -> list[tuple]:
        """The show's imported log rows from one kind of file, oldest first: (ts, source, msg, doc)."""
        like = source_prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        return self._db.execute(
            "SELECT ts, source, msg, doc FROM device_log WHERE show_id = ? AND proto = 'vendor_log' "
            "AND source LIKE ? ESCAPE '\\' ORDER BY ts, id", (show_id, like)).fetchall()

    def show_row(self, show_id: int) -> dict | None:
        row = self._db.execute("SELECT id, name, started, ended, event_id, day FROM shows WHERE id = ?",
                               (show_id,)).fetchone()
        return None if row is None else {"id": row[0], "name": row[1], "started": row[2], "ended": row[3],
                                         "event_id": row[4], "day": row[5]}

    def event_show_ids(self, event_id: int) -> list[int]:
        return [r[0] for r in self._db.execute("SELECT id FROM shows WHERE event_id = ? ORDER BY id", (event_id,))]

    # -------------------------------------------------------------- hub runs
    def begin_run(self, version: str, doc: dict | None = None) -> dict | None:
        """Record that the hub started.  Returns the previous run if it never stopped cleanly
        (crash, kill, power cut, PC shut down): {"id", "started", "last_seen", "down_s"}."""
        now = time.time()
        prev = self._db.execute(
            "SELECT id, started, last_seen, stopped FROM hub_runs ORDER BY id DESC LIMIT 1").fetchone()
        self.run_id = self._db.execute(
            "INSERT INTO hub_runs (started, last_seen, version, doc) VALUES (?, ?, ?, ?)",
            (now, now, version or "", json.dumps(doc, separators=(",", ":")) if doc is not None else None)).lastrowid
        self._db.commit()
        self._last_heartbeat = now
        self.previous_clean_stop = None
        if prev is not None and prev[3] is not None:
            # The previous run stopped cleanly: say when and why, so the hub can tell a
            # computer restart (e.g. systemd stopping Stagewatch on reboot) from a quiet stop.
            row = self._db.execute("SELECT stopped, stop_reason FROM hub_runs WHERE id = ?", (prev[0],)).fetchone()
            try:
                stopped = float(row[0])
                if stopped == stopped and stopped not in (float("inf"), float("-inf")):
                    self.previous_clean_stop = {"id": prev[0], "stopped": stopped, "reason": row[1] or "",
                                                "down_s": max(0.0, now - stopped)}
            except (TypeError, ValueError):
                pass
            return None
        if prev is None:
            return None
        try:  # a damaged or hand-edited row must never stop the hub starting
            last_seen = float(prev[2])
            if last_seen != last_seen or last_seen in (float("inf"), float("-inf")):
                return None
            return {"id": prev[0], "started": prev[1], "last_seen": last_seen, "down_s": max(0.0, now - last_seen)}
        except (TypeError, ValueError):
            return None

    def _rebase_young_show(self, now: float, step_s: float) -> None:
        """A computer with no battery clock starts on a date long ago and is set right by network time a
        little later.  A show started just before such a big step forward would keep the wrong start for
        good (its day report is then refused as far too long), so its start moves with the clock.  Only a
        show less than an hour old before a step of a day or more; readings are not touched."""
        if step_s < YOUNG_SHOW_STEP_S:
            return
        before = now - step_s
        if self.show_started is None or not (before - YOUNG_SHOW_AGE_S <= self.show_started <= before + 1.0):
            return
        try:
            self._db.execute("UPDATE shows SET started = ? WHERE id = ?", (self.show_started + step_s, self.show_id))
            self._db.commit()
            self.show_started += step_s
            log.warning("The current show started before the clock was set; its start was moved to the new time")
        except sqlite3.Error as e:
            log.error("Could not move the show start with the clock (%s)", type(e).__name__)

    def clock_stepped(self, step_s: float) -> None:
        """The computer's clock was deliberately stepped: restart the heartbeat timer on the new time and, for a
        step back, pull this run's start and last-seen times back with it, so a later restart is not reported
        as "the clock moved backwards" or as a long gap. Old readings are not touched."""
        now = time.time()
        self._last_heartbeat = now
        self._rebase_young_show(now, step_s)
        if self.run_id is None:
            return
        try:
            self._db.execute("UPDATE hub_runs SET last_seen = ?, started = MIN(started, ?) WHERE id = ?",
                             (now, now, self.run_id))
            self._db.commit()
        except sqlite3.Error as e:
            log.error("Could not record the clock step in the run record (%s)", type(e).__name__)

    def set_run_stop_reason(self, run_id: int, reason: str) -> None:
        """Say why an earlier run that never stopped cleanly ended (``stopped`` stays empty: the
        exact time is not known, ``last_seen`` is the last sign of life)."""
        try:
            self._db.execute("UPDATE hub_runs SET stop_reason = ? WHERE id = ? AND stopped IS NULL",
                             (reason, run_id))
            self._db.commit()
        except sqlite3.Error as e:
            log.error("Could not record why the previous run ended (%s)", type(e).__name__)

    def runs(self, limit: int = 50) -> list[dict]:
        rows = self._db.execute("SELECT id, started, last_seen, stopped, stop_reason, version, doc "
                                "FROM hub_runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [{"id": r[0], "started": r[1], "last_seen": r[2], "stopped": r[3], "stop_reason": r[4],
                 "version": r[5], "doc": json.loads(r[6]) if r[6] else None} for r in rows]

    # ------------------------------------------------------------ entity meta
    def upsert_entity_meta(self, entity_id: str, device_id: str, kind: str, unit: str = "",
                           name: str = "", device_name: str = "", area: str = "",
                           doc: dict | None = None) -> bool:
        """Describe an entity for history and reports.  Writes only when something changed
        (compared in memory), so reconnects cost nothing.  Returns True if it wrote."""
        doc_text = json.dumps(doc, sort_keys=True, separators=(",", ":")) if doc is not None else None
        row = (device_id, kind, unit or "", name or "", device_name or "", area or "", doc_text)
        if self._meta.get(entity_id) == row:
            return False
        self._db.execute(
            "INSERT INTO entity_meta (entity_id, device_id, kind, unit, name, device_name, area, updated, doc) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(entity_id) DO UPDATE SET "
            "device_id = excluded.device_id, kind = excluded.kind, unit = excluded.unit, name = excluded.name, "
            "device_name = excluded.device_name, area = excluded.area, updated = excluded.updated, "
            "doc = excluded.doc", (entity_id, *row[:6], time.time(), doc_text))
        self._db.commit()
        self._meta[entity_id] = row
        return True

    def entity_meta(self) -> dict[str, dict]:
        rows = self._db.execute("SELECT entity_id, device_id, kind, unit, name, device_name, area, updated, doc "
                                "FROM entity_meta").fetchall()
        return {r[0]: {"device_id": r[1], "kind": r[2], "unit": r[3], "name": r[4], "device_name": r[5],
                       "area": r[6], "updated": r[7], "doc": json.loads(r[8]) if r[8] else None} for r in rows}

    # ------------------------------------------------------------------ close
    def close(self, reason: str = "stop") -> None:
        """Clean stop: flush, mark the run stopped (``reason``: stop | update | rollback), close."""
        if self._closed:
            return
        try:
            self.flush()
            if self.run_id is not None:
                now = time.time()
                self._db.execute("UPDATE hub_runs SET stopped = ?, last_seen = ?, stop_reason = ? WHERE id = ?",
                                 (now, now, reason if reason in STOP_REASONS else "stop", self.run_id))
                self._db.commit()
        except sqlite3.Error as e:
            log.error("Could not record the clean stop (%s)", type(e).__name__)
        finally:
            self._closed = True
            self._db.close()
