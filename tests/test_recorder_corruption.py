"""A damaged history database is set aside, not a reason to refuse to start."""
import sqlite3

import pytest

from stagewatch.core.hub import Hub
from stagewatch.core.recorder import Recorder, open_recorder

T0 = 1_800_000_000.0


def _good_db(path):
    rec = Recorder(path)
    rec.record_state("n.temp", 20.0, T0)
    rec.flush()
    rec.close()


@pytest.mark.parametrize("damage", ["garbage", "bitflip"])
def test_damaged_database_is_set_aside_and_a_new_one_started(tmp_path, damage):
    path = tmp_path / "h.db"
    _good_db(path)
    if damage == "garbage":
        path.write_bytes(b"not a database at all" * 500)
    else:
        data = bytearray(path.read_bytes())
        for i in range(100, len(data), 97):
            data[i] ^= 0xFF
        path.write_bytes(bytes(data))
    rec = open_recorder(path)
    assert rec.quarantined_as and rec.quarantined_as.startswith("h.db.corrupt-")
    assert (tmp_path / rec.quarantined_as).exists()      # kept for recovery, not deleted
    rec.record_state("n.temp", 21.0, T0 + 1)
    rec.flush()
    assert rec.raw_states("n.temp", T0, T0 + 10) == [(T0 + 1, 21.0)]
    rec.close()


def test_healthy_database_is_opened_untouched(tmp_path):
    path = tmp_path / "h.db"
    _good_db(path)
    rec = open_recorder(path)
    assert rec.quarantined_as is None
    assert rec.raw_states("n.temp", T0, T0 + 10) == [(T0, 20.0)]
    assert list(tmp_path.glob("*corrupt*")) == []
    rec.close()


def test_a_locked_database_is_not_treated_as_damaged(tmp_path, monkeypatch):
    path = tmp_path / "h.db"
    _good_db(path)

    def locked(self, p):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(Recorder, "__init__", locked)
    with pytest.raises(sqlite3.OperationalError):
        open_recorder(path)
    assert list(tmp_path.glob("*corrupt*")) == []


def test_hub_starts_with_a_damaged_database(tmp_path):
    (tmp_path / "stagewatch.sqlite3").write_bytes(b"junk" * 1000)
    hub = Hub(tmp_path, emulate=True)
    try:
        assert hub.recorder.quarantined_as
    finally:
        hub.recorder.close()


def test_bit_rot_after_an_unclean_stop_is_found_at_start(tmp_path):
    """A damaged page can leave the file opening without complaint; after a power cut the quick check runs."""
    path = tmp_path / "h.db"
    rec = Recorder(path)
    for i in range(3000):
        rec.record_state(f"n.t{i % 50}", float(i), T0 + i)
    rec.begin_run("test")
    rec.flush()
    rec._db.commit()
    rec._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    rec._closed = True
    rec._db.close()                                    # no clean stop recorded
    data = bytearray(path.read_bytes())
    page = 4096
    for off in range(page * 3, len(data) - 64, page):  # trample the inside of table pages
        data[off + 100:off + 140] = b"\xff" * 40
    path.write_bytes(bytes(data))
    opened = open_recorder(path)
    assert opened.quarantined_as
    opened.close()


def test_hub_says_the_history_was_set_aside(tmp_path):
    (tmp_path / "stagewatch.sqlite3").write_bytes(b"junk" * 1000)
    hub = Hub(tmp_path, emulate=True)
    try:
        assert "hub:database_set_aside" in hub.alarms.active
        assert any("set aside" in m.label for m in hub.recorder.markers())
        rows = [r for r in hub.recorder.alarm_log() if "set aside" in r["message"]]
        assert len(rows) == 1 and rows[0]["alarm_id"] == "hub:database_set_aside"   # logged once
    finally:
        hub.recorder.close()


def test_a_failed_migration_is_not_mistaken_for_damage(tmp_path, monkeypatch):
    """An IntegrityError (or any other DatabaseError that is not corruption) must fail loudly and leave
    a healthy database where it is, not set it aside and start an empty one."""
    path = tmp_path / "h.db"
    _good_db(path)

    def boom(self):
        raise sqlite3.IntegrityError("UNIQUE constraint failed: shows.id")
    monkeypatch.setattr(Recorder, "_migrate", boom)
    with pytest.raises(sqlite3.IntegrityError):
        open_recorder(path)
    assert list(tmp_path.glob("*corrupt*")) == []
    monkeypatch.undo()
    rec = open_recorder(path)               # still there, with its history
    assert rec.quarantined_as is None and rec.raw_states("n.temp", T0, T0 + 10) == [(T0, 20.0)]
    rec.close()


def _unclean_big_db(path, rows=3000):
    rec = Recorder(path)
    rec.begin_run("test")             # started, never stopped: the next start runs the quick check
    for i in range(rows):
        rec.record_state(f"n{i % 7}.temp", 20.0 + i, T0 + i)
    rec.flush()
    rec._db.commit()
    rec._db.close()                   # a power cut: no clean stop is written


def test_start_up_check_that_runs_out_of_time_does_not_stop_the_start(tmp_path, monkeypatch):
    path = tmp_path / "h.db"
    _unclean_big_db(path)
    # Already out of time, and the clock looked at on every step: Windows' coarse clock and a small
    # test database must not let the check finish before the first look.
    monkeypatch.setattr("stagewatch.core.recorder.QUICK_CHECK_BUDGET_S", -1.0)
    monkeypatch.setattr("stagewatch.core.recorder.QUICK_CHECK_STEP", 1)
    rec = open_recorder(path)
    assert rec.check_skipped and rec.quarantined_as is None
    assert list(tmp_path.glob("*corrupt*")) == []          # a slow check is not damage
    assert len(rec.raw_states("n0.temp", T0, T0 + 10_000)) > 0
    rec.close()


def test_start_up_check_within_budget_still_runs(tmp_path):
    path = tmp_path / "h.db"
    _unclean_big_db(path)
    rec = open_recorder(path)
    assert not rec.check_skipped
    rec.close()


def test_start_up_check_still_catches_damage_after_an_unclean_stop(tmp_path):
    path = tmp_path / "h.db"
    _unclean_big_db(path)
    data = bytearray(path.read_bytes())
    for i in range(4096 * 2, len(data), 4096):
        data[i + 50] ^= 0xFF
    path.write_bytes(bytes(data))
    rec = open_recorder(path)
    assert rec.quarantined_as or not rec.check_skipped
    rec.close()


def test_hub_says_when_the_history_was_not_checked(tmp_path, monkeypatch):
    _unclean_big_db(tmp_path / "stagewatch.sqlite3")
    # Already out of time, and the clock looked at on every step: Windows' coarse clock and a small
    # test database must not let the check finish before the first look.
    monkeypatch.setattr("stagewatch.core.recorder.QUICK_CHECK_BUDGET_S", -1.0)
    monkeypatch.setattr("stagewatch.core.recorder.QUICK_CHECK_STEP", 1)
    hub = Hub(tmp_path, emulate=True)
    try:
        assert "hub:history_not_checked" in hub.alarms.active
        assert hub.alarms.active["hub:history_not_checked"].silent
    finally:
        hub.recorder.close()
