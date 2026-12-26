"""After a restart the day's figures are rebuilt from thinned rows (a steady reading is stored once a minute):
steady stretches must not turn into "not reading" gaps, and the day's peak demand must survive."""
from stagewatch.core.recorder import Recorder
from stagewatch.integrations.shelly import calc
from stagewatch.integrations.shelly import dayfigures as df
from stagewatch.integrations.shelly.replay import REPLAY_GAP_S, Rebuild

T0 = 1_800_000_000.0
EID = "meter.power"


def _recorded(tmp_path, seconds=1200, step=3):
    """A meter read every ``step`` s: 0 W, then a steady 1500 W from 300 s on (so stored once a minute)."""
    rec = Recorder(tmp_path / "h.db")
    live_d, live_f = calc.Demand(300.0, 30.0), df.DayFigures("power", False, "2026-12-26")
    for t in range(0, seconds, step):
        v = 0.0 if t < 300 else 1500.0
        rec.record_state(EID, v, T0 + t)
        live_d.feed(v, T0 + t)
        live_f.feed(v, T0 + t)
    rec.flush()
    return rec, live_d, live_f, T0 + seconds


def test_rebuilt_demand_and_day_figures_match_live_ones(tmp_path):
    rec, live_d, live_f, now = _recorded(tmp_path)
    assert not live_d.had_gap and live_d.peak == 1500.0
    d, f = calc.Demand(300.0, 30.0), df.DayFigures("power", False, "2026-12-26")
    Rebuild(rec, EID, lambda: T0 - 10, now, d)
    Rebuild(rec, EID, lambda: T0 - 10, now, f)
    assert not d.had_gap and d.peak == 1500.0 and not d.peak_incomplete        # was None / incomplete
    assert d.day_avg is not None and abs(d.day_avg - live_d.day_avg) < 60.0     # the ramp is not seen between rows
    assert f.gaps == [] and f.high[0] == 1500.0                                 # was a "gap" every minute


def test_first_live_reading_joins_the_replay_then_gaps_count_again(tmp_path):
    rec, _, _, now = _recorded(tmp_path)
    d = calc.Demand(300.0, 30.0)
    rb = Rebuild(rec, EID, lambda: T0 - 10, now, d)
    rb.feed(1500.0, now + 5)                 # the last stored row is up to a heartbeat old: still joined
    assert not d.had_gap and d.replay_gap_s is None
    rb.feed(1500.0, now + 5 + 31)            # a real silence after that is a gap again
    assert d.had_gap


def test_a_real_outage_longer_than_the_replay_limit_is_still_a_gap(tmp_path):
    rec = Recorder(tmp_path / "h.db")
    for t in (0, 3, 6):
        rec.record_state(EID, 100.0 + t, T0 + t)
    for t in (600, 603):
        rec.record_state(EID, 100.0 + t, T0 + t)
    rec.flush()
    f = df.DayFigures("power", False, "2026-12-26")
    Rebuild(rec, EID, lambda: T0 - 10, T0 + 700, f)
    assert f.gaps == [[T0 + 6, T0 + 600]] and 594 > REPLAY_GAP_S
