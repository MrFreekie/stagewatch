"""Stored readings are thinned: unchanged values repeat only as a heartbeat, changes are written at once."""
from stagewatch.core.recorder import (SITE_MIN_INTERVAL_S, UNCHANGED_HEARTBEAT_S, Recorder)
from stagewatch.core.report import query

T0 = 1_800_000_000.0


def _rec(tmp_path):
    return Recorder(tmp_path / "h.db")


def _rows(rec, eid):
    rec.flush()
    return rec._db.execute("SELECT ts, value FROM states WHERE entity_id = ? ORDER BY ts", (eid,)).fetchall()


def test_unchanged_value_written_once_per_heartbeat(tmp_path):
    rec = _rec(tmp_path)
    for i in range(121):                      # 121 s at 1 Hz, always 20.0
        rec.record_state("n.temp", 20.0, T0 + i)
    # rows at 0, 60 and 120 s
    assert [r[0] - T0 for r in _rows(rec, "n.temp")] == [0, 60, 120]


def test_change_is_written_at_once(tmp_path):
    rec = _rec(tmp_path)
    for i, v in enumerate([20.0, 20.0, 20.5, 20.5, 20.0]):
        rec.record_state("n.temp", v, T0 + i)
    assert _rows(rec, "n.temp") == [(T0, 20.0), (T0 + 2, 20.5), (T0 + 4, 20.0)]


def test_site_values_at_most_every_ten_seconds_and_latest_not_stuck(tmp_path):
    rec = _rec(tmp_path)
    for i in range(25):                       # changes every second
        rec.record_state("site.temperature", 20.0 + i * 0.01, T0 + i)
    got = [r[0] - T0 for r in _rows(rec, "site.temperature")]
    assert got == [0, 10, 20]                 # not every second; each is the value of that second
    assert SITE_MIN_INTERVAL_S == 10.0


def test_gap_stays_a_gap_and_none_is_kept(tmp_path):
    rec = _rec(tmp_path)
    rec.record_state("n.temp", 20.0, T0)
    rec.record_state("n.temp", 20.0, T0 + 60)
    rec.record_state("n.temp", 20.0, T0 + 600)     # nothing offered for 540 s: nothing stored
    rec.record_state("n.temp", None, T0 + 601)
    rec.record_state("n.temp", None, T0 + 602)
    assert _rows(rec, "n.temp") == [(T0, 20.0), (T0 + 60, 20.0), (T0 + 600, 20.0), (T0 + 601, None)]


def test_clock_step_back_and_new_show_write(tmp_path):
    rec = _rec(tmp_path)
    rec.record_state("n.temp", 20.0, T0 + 100)
    rec.record_state("n.temp", 20.0, T0 + 50)      # clock stepped back
    assert len(_rows(rec, "n.temp")) == 2
    rec.start_show("Two")
    rec.record_state("n.temp", 20.0, T0 + 51)      # first row of the new show
    assert len(_rows(rec, "n.temp")) == 3


def test_extremes_history_and_report_match_dense(tmp_path):
    thin = _rec(tmp_path)
    vals = [20.0] * 40 + [22.5] * 40 + [19.0] * 40 + [20.0] * 40     # 160 s at 1 Hz
    for i, v in enumerate(vals):
        thin.record_state("n.temp", v, T0 + i)
    ex = thin.extremes("n.temp", T0, T0 + 200)
    assert ex == {"low": [T0 + 80, 19.0], "high": [T0 + 40, 22.5]}   # as dense data would give
    # time-weighted report mean over 0..160 s: (40*20 + 40*22.5 + 40*19 + 40*20) / 160 = 20.375
    rows = _rows(thin, "n.temp")
    st = query.summarise(rows, T0, T0 + 160)
    assert st.gaps == []
    assert abs(st.integral / st.covered_s - 20.375) < 1e-9
    assert st.min == 19.0 and st.max == 22.5


def test_growth_per_hour_one_hertz_feed(tmp_path):
    rec = _rec(tmp_path)
    for i in range(3600):
        for e in ("site.temperature", "site.humidity", "site.pressure", "site.speed_of_sound", "site.dew_point"):
            rec.record_state(e, 1.0, T0 + i)       # unchanged site values
        rec.record_state("n.temp", 20.0 + (i // 600) * 0.1, T0 + i)   # steps every 10 min
    rec.flush()
    n = rec._db.execute("SELECT COUNT(*) FROM states").fetchone()[0]
    # five unchanged site values: 60 rows each; node: 6 steady spells of 600 s = 10 rows each (the first
    # row of a spell is the change itself) -> 720 instead of 21 600
    assert n == 5 * 60 + 6 * 10
    assert UNCHANGED_HEARTBEAT_S == 60.0


# ------------------------------------------------- averages weigh time, not stored rows
def _feed(rec, eid, seconds, value_at):
    for i in range(seconds):
        rec.record_state(eid, value_at(i), T0 + i)


def _idle_then_busy(rec, eid="m.power"):
    """0 W for 8 min (stored once a minute), then 1990/2010 W flicker for 4 min (a row a second)."""
    _feed(rec, eid, 720, lambda i: 0.0 if i < 480 else (1990.0 if i % 2 else 2010.0))
    rec.flush()


def test_history_mean_is_time_weighted_not_row_weighted(tmp_path):
    rec = _rec(tmp_path)
    _idle_then_busy(rec)
    true_mean = 240 * 2000.0 / 720          # 666.7 W over the 12 minutes
    out = rec.history(["m.power"], T0, T0 + 720, max_points=1)["m.power"]
    assert len(out) == 1
    assert abs(out[0][1] - true_mean) < 15.0           # row-weighted it read 1938 W


def test_history_buckets_each_read_their_own_time(tmp_path):
    rec = _rec(tmp_path)
    _idle_then_busy(rec)
    vals = [v for _, v in rec.history(["m.power"], T0, T0 + 720, max_points=5)["m.power"]]   # 144 s buckets
    assert vals[:3] == [0.0, 0.0, 0.0]
    assert 1300.0 < vals[3] < 1370.0                    # 96 s of 0 W and 48 s of 2000 W: true 1335 W (was 2003)
    assert abs(vals[4] - 2000.0) < 15.0


def test_history_dense_rows_average_as_before(tmp_path):
    rec = _rec(tmp_path)
    _feed(rec, "m.power", 100, lambda i: float(i))      # a changing reading, one row a second
    out = rec.history(["m.power"], T0, T0 + 100, max_points=1)["m.power"]
    assert abs(out[0][1] - 49.5) < 1e-6


def test_history_not_available_gap_is_not_counted(tmp_path):
    rec = _rec(tmp_path)
    rec.record_state("m.power", 1000.0, T0)
    rec.record_state("m.power", None, T0 + 30)          # reading lost: the 1000 W stops holding here
    rec.record_state("m.power", 0.0, T0 + 600)
    rec.flush()
    out = rec.history(["m.power"], T0, T0 + 700, max_points=1)["m.power"]
    assert out[0][1] < 400.0                            # 30 s of 1000 W and ~90 s of 0 W, not the 600 s gap


def test_series_and_trend_use_the_same_time_weighting(tmp_path):
    rec = _rec(tmp_path)
    _idle_then_busy(rec)
    got = rec.series("m.power", T0, T0 + 720, bucket_s=720.0)
    assert len(got) == 1 and abs(got[0][1] - 240 * 2000.0 / 720) < 15.0
    tr = rec.trend_threaded(["m.power"], T0, T0 + 720, 1)["m.power"]
    assert len(tr) == 1 and abs(tr[0][1] - 240 * 2000.0 / 720) < 15.0


# ------------------------------------------------- short report excerpts still see a reading that is holding
def test_short_excerpt_inside_a_flat_stretch_still_has_the_reading(tmp_path):
    rec = _rec(tmp_path)
    for i in range(300):                       # 20.0 for 5 minutes: rows at 0, 60, 120, 180, 240
        rec.record_state("n.temp", 20.0, T0 + i)
    rec.flush()
    start, end = T0 + 130, T0 + 150            # 20 s between two stored rows: none of its own
    rows = query.iter_rows(rec._db, rec.show_id, "n.temp", start, end, lead_in=query.HOLD_S)
    st = query.summarise(rows, start, end)
    assert st.n == 1 and st.min == st.max == 20.0 and st.mean == 20.0      # was "no readings recorded"
    assert st.coverage == 1.0 and st.gaps == []


def test_excerpt_start_joins_the_reading_before_it_and_a_stale_one_is_not_used(tmp_path):
    rec = _rec(tmp_path)
    rec.record_state("n.temp", 20.0, T0)
    rec.record_state("n.temp", 21.0, T0 + 50)
    rec.record_state("n.temp", 25.0, T0 + 1000)
    rec.flush()
    rows = query.iter_rows(rec._db, rec.show_id, "n.temp", T0 + 40, T0 + 100, lead_in=query.HOLD_S)
    st = query.summarise(rows, T0 + 40, T0 + 100)
    assert st.covered_s == 60.0 and st.coverage == 1.0                      # 10 s of 20.0 then 50 s of 21.0
    assert abs(st.mean - 20.8333) < 0.001 and st.min == 20.0 and st.max == 21.0
    rows = query.iter_rows(rec._db, rec.show_id, "n.temp", T0 + 600, T0 + 620, lead_in=query.HOLD_S)
    st = query.summarise(rows, T0 + 600, T0 + 620)
    assert st.n == 0 and st.gaps == [(T0 + 600, T0 + 620)]                  # the last reading is 550 s old: no data
