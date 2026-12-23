"""The L-Acoustics amplifier integration through the hub: simulated amps with injected time, entities and
roles, alarms, markers (live only, never clip or limit), failing and old-firmware amps, and the login kept
out of the config, diagnostics and admin state."""

from __future__ import annotations

import json
import os
import stat

import pytest

from stagewatch.core.config import LA_AMP_MAX_UNITS, Config, LaAmpConfig
from stagewatch.core.hub import Hub
from stagewatch.core.model import Kind, Status
from stagewatch.diagnostics import redact_config
from stagewatch.integrations.laamp import MANIFEST, InUse, LaAmpIntegration, seed_emulate_amps
from stagewatch.integrations.laamp.client import AmpError
from test_laamp import _mon
from test_ontime import until
from test_rme_integration import Ticker

AMP1, AMP2 = "laamp_amp_1", "laamp_amp_2"


@pytest.fixture
def hub(tmp_path):
    h = Hub(tmp_path, emulate=True)
    yield h
    h.recorder.close()


def labels(hub) -> list[str]:
    return [m.label for m in hub.recorder.markers()]


def alarm_ids(hub) -> set[str]:
    return {a for a in hub.alarms.active if a.startswith("laamp:")}


def test_config_validation_and_lenient_load():
    ok = LaAmpConfig(id="FOH Amp", host="192.168.1.20")
    assert ok.id == "foh_amp" and ok.port == 80 and ok.poll_s == 5
    for bad in ({"host": "amp.local"}, {"host": "10.0.0.1", "poll_s": 1}, {"host": "10.0.0.1", "port": True}):
        with pytest.raises(ValueError):
            LaAmpConfig(id="x", **bad)
    assert not {"user", "password", "login"} & set(LaAmpConfig.model_fields)
    cfg = Config.model_validate({"la_amp_devices": [
        {"id": "a", "host": "10.0.0.1"}, {"id": "a", "host": "10.0.0.2"}, {"id": "b", "host": "10.0.0.1"},
        {"id": "c", "host": "nonsense"}, *[{"id": f"u{i}", "host": f"10.1.{i // 200}.{i % 200 + 1}"} for i in range(80)]]})
    assert [d.id for d in cfg.la_amp_devices][:2] == ["a", "u0"] and len(cfg.la_amp_devices) == LA_AMP_MAX_UNITS
    assert Config.model_validate({"la_amp_devices": "junk"}).la_amp_devices == []


async def test_simulated_amps_one_goes_into_protect_and_recovers(hub):
    tk = Ticker()
    assert seed_emulate_amps(hub.config) is True and seed_emulate_amps(hub.config) is False
    integ = LaAmpIntegration(hub, emulate=True, clock=tk.clock, sleep=tk.sleep)
    hub.add_integration(integ)
    await integ.start()
    try:
        await tk.step(0)
        await until(lambda: AMP1 in hub.devices and AMP2 in hub.devices and hub.devices[AMP2].status == Status.OK)
        assert hub.devices[AMP1].role == "equipment" and alarm_ids(hub) == set() and labels(hub) == []
        assert hub.entities[f"{AMP1}.temperature"].locked_equipment and hub.entities[f"{AMP1}.temperature"].kind == Kind.TEMPERATURE
        await tk.step(10, 25)                                   # t = 250 s: amp 2 channel 3 is in protect from 240 s
        await until(lambda: any("channel 3" in t for t in labels(hub)))
        assert hub.devices[AMP2].status == Status.COMPROMISED and hub.devices[AMP1].status == Status.OK
        assert "laamp:amp_2:ch3_state" in alarm_ids(hub)
        assert all(a.silent for a in hub.alarms.active.values() if a.id.startswith("laamp:"))
        await tk.step(10, 13)                                   # t = 380 s: recovered
        await until(lambda: any("cleared" in t for t in labels(hub)))
        assert hub.devices[AMP2].status == Status.OK and alarm_ids(hub) == set()
        assert not any("clip" in t.lower() or "limit" in t.lower() for t in labels(hub))   # clip and limit flicker all the time
        msg = hub.snapshot()["la_amps"]
        assert [a["name"] for a in msg["amps"]] == ["Amp 1", "Amp 2"] and msg["amps"][0]["status"] == "ok"
        assert "192.0.2" not in json.dumps(msg) and "EMULATED" not in json.dumps(msg)
    finally:
        await integ.stop()


async def test_failure_marks_missing_offline_marker_only_after_being_up_and_old_firmware(hub):
    tk = Ticker()
    state = {"mode": "fail"}

    async def fake_poll(host, creds, port, slow):
        if state["mode"] == "fail":
            raise AmpError("The amplifier did not answer")
        fw = "2.12.0.1" if state["mode"] == "old" else "2.17.0.1"
        return {"monitor": _mon(), "info": {"name": "LA12X", "firmware_version": fw}}

    hub.config.la_amp_devices = [LaAmpConfig(id="amp_1", host="192.168.1.20", name="Amp 1", poll_s=5)]
    integ = LaAmpIntegration(hub, poll_fn=fake_poll, clock=tk.clock, sleep=tk.sleep)
    hub.add_integration(integ)
    await integ.start()
    try:
        await tk.step(0)
        await until(lambda: AMP1 in hub.devices and hub.devices[AMP1].status == Status.MISSING)
        assert labels(hub) == []
        state["mode"] = "ok"
        await tk.step(60, 2)
        await until(lambda: hub.devices[AMP1].status == Status.OK)
        state["mode"] = "fail"
        await tk.step(60, 2)
        await until(lambda: hub.devices[AMP1].status == Status.MISSING)
        assert any("went offline" in t for t in labels(hub))
        state["mode"] = "old"
        await tk.step(60, 3)
        await until(lambda: "2.13.0" in hub.devices[AMP1].status_detail)
        assert hub.devices[AMP1].status == Status.MISSING
    finally:
        await integ.stop()


async def test_admin_add_test_update_remove_keep_the_login_out_of_the_config(hub, tmp_path):
    seen = {}

    async def fake_poll(host, creds, port, slow):
        seen["creds"] = creds
        return {"monitor": _mon(), "info": {"name": "LA12X", "unit_name": "FOH 1", "firmware_version": "2.17.0"}}

    integ = LaAmpIntegration(hub, poll_fn=fake_poll)
    hub.add_integration(integ)
    info = await integ.test({"host": "192.168.1.30", "user": "admin", "password": "rest"})
    assert info == {"model": "LA12X", "unit_name": "FOH 1", "firmware": "2.17.0", "channels": 4}
    assert seen["creds"] == ("admin", "rest") and not integ.creds.path.exists()      # a test saves nothing
    cfg = await integ.add({"host": "192.168.1.30", "name": "FOH 1", "user": "admin", "password": "s3cretpw"})
    assert cfg.id == "foh_1" and integ.creds.get("foh_1") == ("admin", "s3cretpw")
    assert stat.S_IMODE(os.stat(integ.creds.path).st_mode) == 0o600
    dumped = json.dumps(hub.config.model_dump(mode="json")) + str(redact_config(hub.config.model_dump(mode="json")))
    assert "s3cretpw" not in dumped and "s3cretpw" not in (hub.data_dir / "config.yaml").read_text()
    status = integ.admin_status()
    assert status["amps"][0]["login_set"] is True and "s3cretpw" not in json.dumps(status)
    assert "s3cretpw" not in json.dumps(integ.info())
    await integ.test({"host": "192.168.1.30"}, "foh_1")
    assert seen["creds"] == ("admin", "s3cretpw")                                    # saved login used when none typed
    with pytest.raises(InUse):
        await integ.add({"host": "192.168.1.30", "name": "again"})
    with pytest.raises(AmpError):
        await integ.add({"host": "8.8.8.8", "name": "public"})
    await integ.update("foh_1", {"poll_s": 10})
    assert integ.creds.get("foh_1") == ("admin", "s3cretpw") and hub.config.la_amp_devices[0].poll_s == 10
    await integ.update("foh_1", {}, clear_login=True)
    assert not integ.creds.has("foh_1")
    await integ.remove("foh_1")
    assert hub.config.la_amp_devices == [] and not integ.creds.has("foh_1")
    with pytest.raises(LookupError):
        await integ.remove("foh_1")


def test_manifest_is_honest(hub):
    m = MANIFEST
    assert (m.domain, m.tier, m.direction, m.iot_class) == ("laamp", "experimental", "in", "local_poll")
    assert "Not yet tested on real kit" in m.description
