"""Things that used to hold up the one event loop (every screen, alarm and tick), and an OSC output
that stopped for good after one mistyped destination."""
import asyncio
import socket
import threading
import time

import httpx
import pytest
from pydantic import ValidationError

from stagewatch.core.actions import SendError, UdpSender
from stagewatch.core.config import OscDestination
from stagewatch.core.dnscache import Resolver
from stagewatch.core.hub import Hub
from stagewatch.core.model import Device, Entity, Kind
from stagewatch.integrations.osc_out import OscOutIntegration
from stagewatch.web.server import OscDestinationBody, create_app

T0 = 1_790_000_000.0


def _hub(tmp_path):
    hub = Hub(tmp_path)
    hub.register_device(Device("m", "m", "test"))
    hub.register_entity(Entity("m.power", "m", "Power", Kind.POWER))
    hub.register_entity(Entity("m.other", "m", "Other", Kind.POWER))
    return hub


# ------------------------------------------------------------------ /api/history
async def _gaps_while(coro, interval=0.02):
    """Run ``coro`` while a ticker runs on the same loop; return (result, longest gap between ticks)."""
    gaps, stop = [], False

    async def ticker():
        last = time.monotonic()
        while not stop:
            await asyncio.sleep(interval)
            now = time.monotonic()
            gaps.append(now - last)
            last = now
    t = asyncio.create_task(ticker())
    await asyncio.sleep(0.05)
    result = await coro
    stop = True
    await t
    return result, max(gaps)


async def test_history_scan_does_not_hold_the_event_loop(tmp_path, monkeypatch):
    hub = _hub(tmp_path)
    seen = {}

    def slow(ids, since, until, points):
        seen["thread"] = threading.current_thread()
        time.sleep(0.6)                         # a long show's worth of rows
        return {i: [] for i in ids}
    monkeypatch.setattr(hub.recorder, "history_threaded", slow)
    app = create_app(hub)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        r, gap = await _gaps_while(c.get("/api/history", params={"entities": "m.power", "since": 0}))
    assert r.status_code == 200
    assert seen["thread"] is not threading.main_thread()
    assert gap < 0.3, f"the loop stood still for {gap:.2f} s"
    hub.recorder.close()


async def test_history_reads_each_entity_once(tmp_path, monkeypatch):
    hub = _hub(tmp_path)
    got = {}

    def spy(ids, since, until, points):
        got["ids"] = ids
        return {i: [] for i in ids}
    monkeypatch.setattr(hub.recorder, "history_threaded", spy)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(hub)), base_url="http://t") as c:
        await c.get("/api/history", params={"entities": ",".join(["m.power"] * 20 + ["m.other", "nope"]), "since": 0})
    assert got["ids"] == ["m.power", "m.other"]
    hub.recorder.close()


async def test_history_still_gives_the_recorded_values(tmp_path):
    hub = _hub(tmp_path)
    for i in range(120):
        hub.recorder.record_state("m.power", float(i), T0 + i)
    hub.recorder.flush()
    want = hub.recorder.history(["m.power"], T0, T0 + 120, 4)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(hub)), base_url="http://t") as c:
        r = await c.get("/api/history", params={"entities": "m.power", "since": T0, "until": T0 + 120, "points": 10})
    assert r.status_code == 200 and r.json()["m.power"]
    assert hub.recorder.history_threaded(["m.power"], T0, T0 + 120, 4) == want
    hub.recorder.close()


# ------------------------------------------------------------------ OSC output
def _drain(rx):
    n = 0
    while True:
        try:
            rx.recvfrom(4096)
            n += 1
        except BlockingIOError:
            return n


async def test_a_mistyped_osc_host_does_not_stop_the_output_for_good(tmp_path):
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.bind(("127.0.0.1", 0))
    rx.setblocking(False)
    port = rx.getsockname()[1]
    hub = Hub(tmp_path)
    hub.config.osc_out.rate_hz = 20
    good = OscDestination(host="127.0.0.1", port=port)
    hub.config.osc_out.destinations = [good]
    osc = OscOutIntegration(hub)
    await osc.start()
    try:
        await asyncio.sleep(0.2)
        assert _drain(rx) > 0
        hub.config.osc_out.destinations = [good, OscDestination(host="192.168.1..10", port=9000)]   # the typo
        await asyncio.sleep(0.3)
        assert not osc._task.done()
        assert "192.168.1..10" in osc.info()["last_error"]
        _drain(rx)
        hub.config.osc_out.destinations = [good]                                                   # corrected
        await asyncio.sleep(0.3)
        assert _drain(rx) > 0
        assert osc.info()["last_error"] == ""
    finally:
        await osc.stop()
        rx.close()
        hub.recorder.close()


def test_the_osc_destination_form_refuses_a_host_that_cannot_exist():
    for bad in ("192.168.1..10", "a" * 70 + ".local"):
        with pytest.raises(ValidationError):
            OscDestinationBody(host=bad, port=9000)
    assert OscDestinationBody(host="touchosc.local", port=9000).host == "touchosc.local"
    assert OscDestinationBody(host="192.168.1.10", port=9000).host == "192.168.1.10"


# ------------------------------------------------------------------ host names
def _slow_lookup(delay, calls):
    def lookup(host, port):
        calls.append(host)
        time.sleep(delay)
        return [(socket.AF_INET, socket.SOCK_DGRAM, 17, "", ("192.168.1.50", port))]
    return lookup


def test_a_slow_name_costs_one_short_wait_not_one_per_send():
    calls = []
    r = Resolver(wait_s=0.1, fail_s=30, lookup=_slow_lookup(0.5, calls))
    t0 = time.monotonic()
    with pytest.raises(OSError):
        r.resolve("laptop.local", 53000)
    assert time.monotonic() - t0 < 0.4
    t0 = time.monotonic()
    for _ in range(50):
        with pytest.raises(OSError):
            r.resolve("laptop.local", 53000)
    assert time.monotonic() - t0 < 0.1          # remembered: no wait
    assert calls == ["laptop.local"]            # and no second lookup
    time.sleep(0.6)                             # the lookup finished in the background
    assert r.resolve("laptop.local", 53000) == (socket.AF_INET, ("192.168.1.50", 53000))


def test_a_name_that_answers_is_looked_up_once_and_a_literal_never():
    calls = []
    r = Resolver(wait_s=0.5, lookup=_slow_lookup(0.0, calls))
    for _ in range(5):
        assert r.resolve("qlab.local", 53000)[1] == ("192.168.1.50", 53000)
    assert r.resolve("10.0.0.2", 9) == (socket.AF_INET, ("10.0.0.2", 9))
    assert calls == ["qlab.local"]


def test_a_name_that_cannot_be_looked_up_fails_cleanly():
    def bad(host, port):
        raise UnicodeError("label empty or too long")
    with pytest.raises(OSError):
        Resolver(lookup=bad).resolve("192.168.1..10", 9)


def test_osc_actions_to_an_unanswered_name_do_not_hold_the_loop():
    sender = UdpSender()
    sender.resolver = Resolver(wait_s=0.1, lookup=_slow_lookup(0.6, []))
    t0 = time.monotonic()
    for _ in range(10):
        with pytest.raises(SendError):
            sender.send("laptop.local", 53000, "/cue/1/start", [])
    assert time.monotonic() - t0 < 0.4
