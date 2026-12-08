"""The UPS (SNMP) integration through the hub: the simulated UPS with injected time, entities and roles,
alarms, markers (live only), an injected poll that fails, secrets kept out of config dumps and diagnostics."""

from __future__ import annotations


import pytest

from stagewatch.core.config import UPS_MAX_UNITS, Config, UpsDeviceConfig
from stagewatch.core.hub import Hub
from stagewatch.core.model import Kind, Status
from stagewatch.diagnostics import redact_config
from stagewatch.integrations.snmpups import MANIFEST, SnmpUpsIntegration, seed_emulate_ups
from stagewatch.integrations.snmpups.client import UpsError
from test_ontime import until
from test_rme_integration import Ticker

DEV = "ups_rack_ups"


@pytest.fixture
def hub(tmp_path):
    h = Hub(tmp_path, emulate=True)
    yield h
    h.recorder.close()


def labels(hub) -> list[str]:
    return [m.label for m in hub.recorder.markers()]


def alarm_ids(hub) -> set[str]:
    return {a for a in hub.alarms.active if a.startswith("snmpups:")}


# ---------------------------------------------------------------- config
def test_config_validation_and_lenient_load():
    ok = UpsDeviceConfig(id="Rack UPS", host="192.168.1.20", version="3", user="u", auth_key="a" * 9, priv_key="b" * 9)
    assert ok.id == "rack_ups" and ok.port == 161 and ok.make == "auto" and ok.poll_s == 10
    for bad in ({"host": "ups.local"}, {"host": "10.0.0.1", "make": "tesla"}, {"host": "10.0.0.1", "version": "4"},
                {"host": "10.0.0.1", "poll_s": 1}, {"host": "10.0.0.1", "port": True},
                {"host": "10.0.0.1", "auth_protocol": "rot13"}):
        with pytest.raises(ValueError):
            UpsDeviceConfig(id="x", **bad)
    cfg = Config.model_validate({"ups_devices": [
        {"id": "a", "host": "10.0.0.1"}, {"id": "a", "host": "10.0.0.2"},      # same id
        {"id": "b", "host": "10.0.0.1"},                                      # same address and port
        {"id": "c", "host": "nonsense"},                                      # unreadable
        *[{"id": f"u{i}", "host": f"10.0.1.{i}"} for i in range(8)]]})
    assert [d.id for d in cfg.ups_devices][:2] == ["a", "u0"] and len(cfg.ups_devices) == UPS_MAX_UNITS
    assert Config.model_validate({"ups_devices": "junk"}).ups_devices == []


def test_secrets_never_leave_in_diagnostics_or_the_admin_state(hub):
    hub.config.ups_devices = [UpsDeviceConfig(id="r", host="192.168.9.9", community="s3cretcommunity",
                                              version="3", user="op", auth_key="authsecret1", priv_key="privsecret1")]
    dumped = str(redact_config(hub.config.model_dump(mode="json")))
    for secret in ("s3cretcommunity", "authsecret1", "privsecret1", "192.168.9.9"):
        assert secret not in dumped


# ---------------------------------------------------------------- the simulated UPS
async def test_simulated_ups_goes_on_battery_and_recovers(hub):
    tk = Ticker()
    assert seed_emulate_ups(hub.config) is True and seed_emulate_ups(hub.config) is False
    integ = SnmpUpsIntegration(hub, emulate=True, clock=tk.clock, sleep=tk.sleep)
    hub.add_integration(integ)
    await integ.start()
    try:
        await tk.step(0)
        await until(lambda: DEV in hub.devices and hub.devices[DEV].status == Status.OK)
        dev = hub.devices[DEV]
        assert dev.role == "equipment" and alarm_ids(hub) == set() and labels(hub) == []   # nothing marked for the first reading
        ent = hub.entities[f"{DEV}.battery_pct"]
        assert ent.locked_equipment and ent.kind == Kind.GENERIC and hub.entities[f"{DEV}.input_v"].kind == Kind.VOLTAGE
        await tk.step(10, 25)                                  # t = 250 s: the simulated power cut began at 240 s
        await until(lambda: any("on battery" in t for t in labels(hub)))
        assert hub.devices[DEV].status == Status.COMPROMISED and "snmpups:rack_ups:battery" in alarm_ids(hub)
        assert all(a.silent for a in hub.alarms.active.values() if a.id.startswith("snmpups:"))
        await tk.step(10, 13)                                  # t = 380 s: mains is back
        await until(lambda: any("back on mains" in t for t in labels(hub)))
        assert hub.devices[DEV].status == Status.OK and alarm_ids(hub) == set()
        assert len([t for t in labels(hub) if "on battery" in t]) == 1                   # marked once
    finally:
        await integ.stop()


async def test_poll_failure_marks_missing_and_marks_offline_only_after_being_up(hub):
    tk = Ticker()
    state = {"fail": True}

    async def fake_poll(cfg):
        if state["fail"]:
            raise UpsError("No answer from the UPS card")
        return "apc", {"output_status": 2, "battery_pct": 90, "runtime_s": 120000}

    hub.config.ups_devices = [UpsDeviceConfig(id="rack_ups", host="192.168.1.20", name="Rack UPS", poll_s=5)]
    integ = SnmpUpsIntegration(hub, poll_fn=fake_poll, clock=tk.clock, sleep=tk.sleep)
    hub.add_integration(integ)
    await integ.start()
    try:
        await tk.step(0)
        await until(lambda: DEV in hub.devices and hub.devices[DEV].status == Status.MISSING)
        assert labels(hub) == []                               # never up: no "went offline" marker
        state["fail"] = False
        await tk.step(60, 2)
        await until(lambda: hub.devices[DEV].status == Status.OK)
        assert hub.entities[f"{DEV}.runtime_s"].value == pytest.approx(20.0)             # 1200 s shown in minutes
        state["fail"] = True
        await tk.step(60, 2)
        await until(lambda: hub.devices[DEV].status == Status.MISSING)
        assert any("went offline" in t for t in labels(hub))
    finally:
        await integ.stop()


async def test_removing_a_unit_removes_its_device_and_alarms(hub):
    tk = Ticker()
    seed_emulate_ups(hub.config)
    integ = SnmpUpsIntegration(hub, emulate=True, clock=tk.clock, sleep=tk.sleep)
    hub.add_integration(integ)
    await integ.start()
    try:
        await tk.step(0)
        await until(lambda: DEV in hub.devices)
        hub.config.ups_devices = []
        await integ.apply()
        assert DEV not in hub.devices and alarm_ids(hub) == set()
    finally:
        await integ.stop()


def test_manifest_is_honest_and_info_has_no_secrets(hub):
    m = MANIFEST
    assert (m.domain, m.tier, m.direction, m.iot_class) == ("snmpups", "experimental", "in", "local_poll")
    assert "sends no setting or command" in m.description and "Not yet tested on real kit" in m.description
    hub.config.ups_devices = [UpsDeviceConfig(id="r", host="192.168.9.9", community="s3cretcommunity")]
    info = SnmpUpsIntegration(hub, emulate=True).info()
    assert "s3cretcommunity" not in str(info) and "192.168.9.9" not in str(info)
