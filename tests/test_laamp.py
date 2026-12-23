"""L-Acoustics amplifiers: parsing, alarm mapping, Digest login, read-only client and password file (no network:
the transport is faked; the JSON is hand-written from field names)."""

import json
import os
import stat

import pytest

from stagewatch.integrations.laamp import client, creds, mapping, parse


def _mon(**over):
    out = {"index": 1, "state": "ok", "temperature_state": "ok", "clip": {"state": False, "count": 0},
           "limit": {"state": False, "count": 0}, "errors": {}}
    mon = {"state": "READY", "error": "ok", "temperature": 41, "humidity": 30, "fuse_protect": "ok",
           "output": [dict(out, index=i) for i in range(1, 5)]}
    mon.update(over)
    return mon


def test_parse_reads_channels_and_ignores_junk():
    r = parse.build({"monitor": _mon(), "info": {"name": "LA12X", "unit_name": "FOH 1"},
                     "fan": {"id": [{"index": 1, "error": False, "ratio": 40}]},
                     "power": {"status": {"smps": True}}, "clock": {"source": {"status": "locked", "locked": True}}})
    assert r.monitor_state == "ready" and r.temperature == 41 and len(r.channels) == 4
    assert r.unit_name == "FOH 1" and r.fans[0].ratio == 40 and r.smps is True and r.clock_locked is True
    bad = parse.build({"monitor": {"state": 5, "temperature": "hot", "humidity": 300, "output": "x"}})
    assert bad.monitor_state is None and bad.temperature is None and bad.humidity is None
    assert bad.channels == [] and "output channels" in bad.missing
    assert parse.build({}).missing == ["monitor"]


def test_parse_accepts_object_keyed_by_index_and_keeps_unknown_words():
    r = parse.build({"monitor": _mon(output={"2": {"state": "Odd"}, "1": {"state": "ok"}})})
    assert [c.index for c in r.channels] == [1, 2] and r.channels[1].state == "odd"


def test_no_alarms_for_a_healthy_amp_and_none_for_clip_or_limit():
    mon = _mon()
    mon["output"][0]["clip"] = {"state": True, "count": 99}
    mon["output"][1]["limit"] = {"state": True, "count": 99}
    r = parse.build({"monitor": mon})
    assert mapping.conditions(r) == {} and mapping.status_key("up", r) == "ok"
    assert r.channels[0].clip is True and r.channels[1].limit is True


def test_faults_levels_and_standby():
    mon = _mon()
    mon["output"][2].update(state="protected", errors={"short_circuit": True, "under_impedance": True})
    mon["output"][0]["temperature_state"] = "high"
    r = parse.build({"monitor": mon, "fan": {"id": [{"index": 2, "error": True}]}})
    c = mapping.conditions(r)
    assert c["ch3_state"][0] == mapping.LEVEL_ALERT and c["ch3_short_circuit"][0] == mapping.LEVEL_ALERT
    assert c["ch3_under_impedance"][0] == mapping.LEVEL_ADVISORY and c["ch1_temp"][0] == mapping.LEVEL_ADVISORY
    assert c["fan2"][0] == mapping.LEVEL_ADVISORY and mapping.status_key("up", r) == "fault"
    over = _mon(); over["output"][0].update(temperature_state="over", errors={"over_temperature": True})
    assert [k for k in mapping.conditions(parse.build({"monitor": over})) if k.startswith("ch1")] == ["ch1_temp"]
    sb = parse.build({"monitor": _mon(state="STANDBY")})
    assert mapping.conditions(sb) == {} and mapping.status_key("up", sb) == "standby"
    assert "monitor" in mapping.conditions(parse.build({"monitor": _mon(state="ERROR")}))
    assert "startup" in mapping.conditions(parse.build({"monitor": _mon(error="power")}))
    assert mapping.status_key("down", None) == "offline" and mapping.status_key("starting", None) == "starting"


def test_message_has_no_address_or_serial():
    r = parse.build({"monitor": _mon(), "info": {"name": "LA12X", "serial": "1680000017"}})
    text = json.dumps(mapping.amp_message("a1", "FOH 1", r, "up", 1.234))
    assert "1680000017" not in text and '"last_age_s": 1.2' in text


def test_firmware_check():
    assert client.firmware_ok("2.13.0.5") and client.firmware_ok("2.17.0") and client.firmware_ok("3.0.0")
    assert client.firmware_ok("2.12.9") is False and client.firmware_ok("") is None


def test_digest_matches_rfc_example():
    # RFC 2617 section 3.5 worked example
    ch = {"realm": "testrealm@host.com", "nonce": "dcd98b7102dd2f0e8b11d0f600bfb0c093", "qop": "auth",
          "opaque": "5ccc069c403ebaf9f0171e9517f40e41"}
    h = client.digest_header(ch, "Mufasa", "Circle Of Life", "/dir/index.html", 1, "0a4f113b")
    assert 'response="6629fae49393a05397450978507c4ef1"' in h and "nc=00000001" in h
    with pytest.raises(client.AmpError):
        client.digest_header({"nonce": "n", "algorithm": "SHA-256"}, "u", "p", "/")
    with pytest.raises(client.AmpError):
        client.digest_header({"nonce": "n", "qop": "auth-int"}, "u", "p", "/")


def _fake(responses, seen):
    def transport(host, port, path, auth):
        seen.append((host, port, path, auth))
        return responses(path, auth)
    return transport


def test_login_answers_a_403_challenge_once():
    seen = []
    chal = 'Digest realm="amp", nonce="abc", qop="auth"'

    def responses(path, auth):
        if auth is None:
            return client.Response(403, b"", chal)
        return client.Response(200, b'{"state":"READY"}')

    assert client.get_json_sync("192.168.1.5", "/api/monitor", ("admin", "rest"), 80, _fake(responses, seen)) == {"state": "READY"}
    assert len(seen) == 2 and seen[1][3].startswith("Digest username=\"admin\"")
    seen.clear()
    with pytest.raises(client.AmpError, match="needs a login"):
        client.get_json_sync("192.168.1.5", "/api/monitor", None, 80, _fake(lambda p, a: client.Response(403, b"", chal), seen))
    assert len(seen) == 1
    with pytest.raises(client.AmpError, match="refused"):
        client.get_json_sync("192.168.1.5", "/x", ("a", "b"), 80, _fake(lambda p, a: client.Response(403, b"", chal), []))


def test_client_refuses_public_addresses_and_hides_details():
    with pytest.raises(client.AmpError, match="private"):
        client.get_json_sync("8.8.8.8", "/api", None)
    for resp, text in ((client.Response(500, b""), r"error \(500\)"), (client.Response(200, b"nope"), "could not be read"),
                       (client.Response(200, b"x" * (client.MAX_BODY + 1)), "too large")):
        with pytest.raises(client.AmpError, match=text) as e:
            client.get_json_sync("10.0.0.2", "/api", ("admin", "pw"), 80, _fake(lambda p, a, r=resp: r, []))
        assert "10.0.0.2" not in str(e.value) and "pw" not in str(e.value)

    def boom(*a):
        raise OSError("10.0.0.2 secret")
    with pytest.raises(client.AmpError, match="did not answer") as e:
        client.get_json_sync("10.0.0.2", "/api", None, 80, boom)
    assert "secret" not in str(e.value)


def test_only_get_is_ever_sent():
    import inspect
    src = inspect.getsource(client)
    assert 'conn.request("GET"' in src
    for verb in ("POST", "PUT", "PATCH", "DELETE"):
        assert f'"{verb}"' not in src


async def test_poll_needs_the_monitor_but_not_the_rest():
    def responses(path, auth):
        if path == "/api/monitor":
            return client.Response(200, json.dumps(_mon()).encode())
        if path == "/api/fan":
            return client.Response(500, b"")
        return client.Response(200, b"{}")

    parts = await client.poll("10.0.0.2", None, 80, True, _fake(responses, []))
    assert set(parts) == {"monitor", "power", "info", "clock"}
    assert "info" not in await client.poll("10.0.0.2", None, 80, False, _fake(responses, []))
    with pytest.raises(client.AmpError):
        await client.poll("10.0.0.2", None, 80, True, _fake(lambda p, a: client.Response(500, b""), []))


def test_credentials_file_is_locked_and_separate(tmp_path):
    store = creds.CredentialStore(tmp_path)
    assert store.get("a1") is None and not store.has("a1")
    store.set("a1", "admin", "rest")
    assert store.get("a1") == ("admin", "rest") and store.has("a1")
    assert stat.S_IMODE(os.stat(store.path).st_mode) == 0o600
    store.set("a2", "admin", "x")
    store.remove("a1")
    assert store.get("a1") is None and store.get("a2") == ("admin", "x")
    with pytest.raises(ValueError):
        store.set("a3", "", "x")
    store.path.write_text("not json")
    assert store.get("a2") is None
    assert not [p for p in tmp_path.iterdir() if p.name != creds.FILE_NAME]
