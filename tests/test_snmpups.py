"""UPS SNMP (APC, standard MIB, Eaton): OID table, parsing, emulator and the read-only client (no network: get_cmd is faked)."""

import asyncio

import pytest

from stagewatch.integrations.snmpups import client, emulate, oids, parse


def test_oid_tables_are_sound():
    for make, table in oids.PROFILES.items():
        names = [o.name for o in table]
        assert len(names) == len(set(names)), make
        assert len({o.oid for o in table}) == len(table), make
        assert all(o.oid.endswith(".0") or o.oid.endswith(".1") for o in table), make
        assert all(o.kind != "enum" or o.enum in oids.ENUMS for o in table), make
        assert {o.group for o in table} <= set(oids.GROUPS)
    assert all(o.oid.startswith("1.3.6.1.4.1.318.1.1.1.") for o in oids.APC)
    assert all(o.oid.startswith("1.3.6.1.2.1.33.1.") for o in oids.RFC1628)
    with pytest.raises(ValueError):
        oids.profile("nope")


def _spec(make, name):
    return next(o for o in oids.profile(make) if o.name == name)


def test_convert_scales_ticks_and_enums_and_limits():
    assert parse.convert(_spec("apc", "runtime_s"), 180000) == 1800.0      # hundredths of a second
    assert parse.convert(_spec("apc", "output_status"), 3) == "on battery"
    assert parse.convert(_spec("apc", "output_status"), 99) == "unknown (99)"  # never guessed
    assert parse.convert(_spec("apc", "battery_pct"), 101) is None         # out of range: no reading
    assert parse.convert(_spec("apc", "battery_pct"), "abc") is None
    assert parse.convert(_spec("apc", "model"), b"Smart-UPS\x00 1000") == "Smart-UPS 1000"
    assert parse.convert(_spec("apc", "load_pct"), None) is None
    assert parse.convert(_spec("rfc1628", "input_hz"), 500) == 50.0        # tenths of a hertz
    assert parse.convert(_spec("rfc1628", "runtime_s"), 20) == 1200.0      # minutes
    assert parse.convert(_spec("rfc1628", "output_status"), 5) == "on battery"


def test_build_records_missing_objects():
    r = parse.build({"battery_pct": 87, "output_status": 2})
    assert r.get("battery_pct") == 87 and r.on_battery is False
    assert "load_pct" in r.missing and "battery_pct" not in r.missing


def test_rfc1628_and_eaton_normalise_to_the_same_fields():
    raw = {"output_status": 5, "battery_pct": 60, "input_hz": 500, "load_pct": 30, "runtime_s": 12}
    r = parse.build(raw, "rfc1628")
    assert r.on_battery is True and r.get("input_hz") == 50.0 and r.get("runtime_s") == 720.0
    # Eaton prefers its own objects; the standard one fills in when the Eaton one is absent
    e = parse.build({**raw, "runtime_x": 900, "battery_pct_x": 55}, "eaton")
    assert e.get("runtime_s") == 900 and e.get("battery_pct") == 55 and e.get("load_pct") == 30
    assert parse.build(raw, "eaton").get("runtime_s") == 720.0


def test_emulator_goes_on_battery_and_recovers():
    assert parse.build(emulate.raw_at(10)).on_battery is False
    cut = parse.build(emulate.raw_at(300))
    assert cut.on_battery is True and cut.get("transfer_cause") == "blackout"
    assert parse.build(emulate.raw_at(emulate.CYCLE_S + 10)).on_battery is False
    assert all(parse.build(emulate.raw_at(t)).get("battery_pct") is not None for t in range(0, 600, 30))


def test_auth_validation():
    client.SnmpAuth(version="2c", community="x").validate()
    for bad in (client.SnmpAuth(version="9"), client.SnmpAuth(version="2c", community=""),
                client.SnmpAuth(version="3", user=""),
                client.SnmpAuth(version="3", user="u", auth_protocol="sha", auth_key="short"),
                client.SnmpAuth(version="3", user="u", auth_protocol="none", priv_protocol="aes128", priv_key="x" * 9)):
        with pytest.raises(client.UpsError):
            bad.validate()


def test_build_auth_for_each_version():
    assert type(client.build_auth(client.SnmpAuth(version="1"))).__name__ == "CommunityData"
    v3 = client.SnmpAuth(version="3", user="u", auth_key="a" * 9, priv_key="b" * 9)
    assert type(client.build_auth(v3)).__name__ == "UsmUserData"


def test_only_private_addresses():
    assert client.is_private("192.168.1.5") and client.is_private("10.0.0.1")
    assert not client.is_private("8.8.8.8") and not client.is_private("ups.example.com")
    with pytest.raises(client.UpsError):
        asyncio.run(client.poll("8.8.8.8", client.SnmpAuth()))


class _Val:
    def __init__(self, n):
        self.n = n

    def __int__(self):
        return self.n


def _fake(monkeypatch, missing=(), fail=None, answer_only=()):
    """Replace get_cmd; records every request so a test can assert nothing but GETs happen."""
    import pysnmp.hlapi.v3arch.asyncio as hl
    calls = []
    by_oid = {o.oid: o for t in oids.PROFILES.values() for o in t}

    async def create(*a, **k):
        return object()

    async def get_cmd(engine, data, target, ctx, *binds, **kw):
        calls.append(list(binds))
        if fail:
            return fail, 0, 0, ()
        for i, oid in enumerate(binds, 1):
            if by_oid[oid].name in missing or (answer_only and oid not in answer_only):
                return None, 2, i, ()
        return None, 0, 0, tuple((oid, _Val(5)) for oid in binds)

    monkeypatch.setattr(hl.UdpTransportTarget, "create", staticmethod(create))
    monkeypatch.setattr(hl, "get_cmd", get_cmd)
    monkeypatch.setattr(hl, "ObjectIdentity", lambda oid: oid)
    monkeypatch.setattr(hl, "ObjectType", lambda oid: oid)
    return calls


def test_poll_reads_all_and_issues_only_get(monkeypatch):
    calls = _fake(monkeypatch)
    raw = asyncio.run(client.poll("192.168.1.9", client.SnmpAuth()))
    assert set(raw) == {o.name for o in oids.APC}
    assert sum(len(c) for c in calls) == len(oids.APC)
    raw = asyncio.run(client.poll("192.168.1.9", client.SnmpAuth(), make="eaton"))
    assert set(raw) == {o.name for o in oids.EATON}
    with pytest.raises(client.UpsError):
        asyncio.run(client.poll("192.168.1.9", client.SnmpAuth(), make="nope"))


def test_poll_error_is_fixed_text(monkeypatch):
    _fake(monkeypatch, fail="requestTimedOut")
    with pytest.raises(client.UpsError) as e:
        asyncio.run(client.poll("192.168.1.9", client.SnmpAuth(community="secret")))
    assert "secret" not in str(e.value) and "192.168" not in str(e.value)


def test_v1_missing_object_is_dropped_not_fatal(monkeypatch):
    _fake(monkeypatch, missing=("load_pct",))
    raw = asyncio.run(client.poll("192.168.1.9", client.SnmpAuth(version="1")))
    assert "load_pct" not in raw and "battery_pct" in raw


def test_auto_falls_back_to_apc(monkeypatch):
    rfc_status = next(o.oid for o in oids.RFC1628 if o.name == "output_status")
    apc_oids = {o.oid for o in oids.APC}
    calls = _fake(monkeypatch, answer_only=apc_oids)
    make, raw = asyncio.run(client.poll_auto("192.168.1.9", client.SnmpAuth(version="1")))
    assert make == "apc" and "battery_pct" in raw
    assert rfc_status in calls[0] or any(rfc_status in c for c in calls)   # the standard MIB was tried first
