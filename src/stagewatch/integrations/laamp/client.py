"""The read-only HTTP client for the L-Acoustics Drive System HTTP API.

Only GET exists here: there is no method that sends a body, so Stagewatch cannot change a setting, mute an
output, reboot or load a configuration. Plain HTTP on port 80 (the amplifier has no HTTPS), so only private
addresses are used, checked again at every request. Digest authentication is done here with the standard
library (no HTTP client is a dependency); the guide says an unauthenticated request gets 403, so a 403 or a
401 that carries a Digest challenge is answered once with the credentials. Errors carry fixed text only: never
an address, a user name or a password.

STATUS: written from the guide and never tried on a real amplifier.
"""

from __future__ import annotations

import asyncio
import hashlib
import http.client
import ipaddress
import json
import os
import re
from dataclasses import dataclass

TIMEOUT_S = 4.0
MAX_BODY = 256 * 1024
MIN_FIRMWARE = (2, 13, 0)
# what one poll reads: name -> path. "info" is read less often than the rest.
FAST_PARTS = {"monitor": "/api/monitor", "fan": "/api/fan", "power": "/api/power"}
SLOW_PARTS = {"info": "/api/info", "clock": "/api/clock"}


class AmpError(Exception):
    """A read failed. The text is fixed and safe to show."""


def is_private(host: str) -> bool:
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_link_local


def firmware_ok(version: str) -> bool | None:
    """True if the firmware is 2.13.0 or later, False if older, None if it cannot be read."""
    m = re.match(r"(\d+)\.(\d+)\.(\d+)", version or "")
    return None if not m else tuple(int(g) for g in m.groups()) >= MIN_FIRMWARE


@dataclass
class Response:
    status: int
    body: bytes
    www_authenticate: str = ""


def _transport(host: str, port: int, path: str, auth: str | None) -> Response:
    """One GET (blocking: run it in a thread). Connection: close, no redirects followed."""
    conn = http.client.HTTPConnection(host, port, timeout=TIMEOUT_S)
    try:
        headers = {"Connection": "close", "Accept": "application/json"}
        if auth:
            headers["Authorization"] = auth
        conn.request("GET", path, headers=headers)
        r = conn.getresponse()
        return Response(r.status, r.read(MAX_BODY + 1), r.getheader("WWW-Authenticate") or "")
    finally:
        conn.close()


def _challenge(header: str) -> dict | None:
    if not header.lower().startswith("digest "):
        return None
    return {k.lower(): v1 or v2 for k, v1, v2 in re.findall(r'(\w+)=(?:"([^"]*)"|([^\s,]+))', header[7:])}


def digest_header(ch: dict, user: str, password: str, path: str, nc: int = 1, cnonce: str | None = None) -> str:
    """RFC 7616 Digest, MD5, ``qop=auth`` (or none). Raises AmpError for a scheme this build does not do."""
    algo = ch.get("algorithm", "MD5").upper()
    if algo not in ("MD5", "MD5-SESS") or "nonce" not in ch:
        raise AmpError("The amplifier asked for a login method that is not supported")
    h = lambda s: hashlib.md5(s.encode("utf-8")).hexdigest()  # noqa: E731 - the protocol's hash, not a secret store
    cnonce = cnonce or os.urandom(8).hex()
    ncs = f"{nc:08x}"
    ha1 = h(f"{user}:{ch.get('realm', '')}:{password}")
    if algo == "MD5-SESS":
        ha1 = h(f"{ha1}:{ch['nonce']}:{cnonce}")
    ha2 = h(f"GET:{path}")
    qops = [q.strip() for q in ch.get("qop", "").split(",") if q.strip()]
    if "auth" in qops:
        resp = h(f"{ha1}:{ch['nonce']}:{ncs}:{cnonce}:auth:{ha2}")
        tail = f', qop=auth, nc={ncs}, cnonce="{cnonce}"'
    elif not qops:
        resp, tail = h(f"{ha1}:{ch['nonce']}:{ha2}"), ""
    else:
        raise AmpError("The amplifier asked for a login method that is not supported")
    out = (f'Digest username="{user}", realm="{ch.get("realm", "")}", nonce="{ch["nonce"]}", uri="{path}", '
           f'response="{resp}", algorithm={algo}{tail}')
    if ch.get("opaque"):
        out += f', opaque="{ch["opaque"]}"'
    return out


def get_json_sync(host: str, path: str, creds: tuple[str, str] | None, port: int = 80, transport=_transport):
    if not is_private(host):
        raise AmpError("Use a private network address")
    try:
        r = transport(host, port, path, None)
        if r.status in (401, 403) and creds is not None:
            ch = _challenge(r.www_authenticate)
            if ch is not None:
                r = transport(host, port, path, digest_header(ch, creds[0], creds[1], path))
    except AmpError:
        raise
    except (OSError, http.client.HTTPException):
        raise AmpError("The amplifier did not answer") from None
    if r.status in (401, 403):
        raise AmpError("The amplifier refused the login" if creds is not None else "The amplifier needs a login")
    if r.status != 200:
        raise AmpError(f"The amplifier answered with an error ({r.status})")
    if len(r.body) > MAX_BODY:
        raise AmpError("The amplifier's answer was too large")
    try:
        return json.loads(r.body.decode("utf-8"))
    except ValueError:
        raise AmpError("The amplifier's answer could not be read") from None


async def get_json(host: str, path: str, creds, port: int = 80, transport=_transport):
    return await asyncio.to_thread(get_json_sync, host, path, creds, port, transport)


async def poll(host: str, creds, port: int = 80, slow: bool = True, transport=_transport) -> dict:
    """One poll: the fast subtrees one after another (one request at a time), plus the slow ones when asked.
    The monitor is required; a failed fan, power, clock or info read is left out. Returns name -> JSON."""
    parts: dict = {"monitor": await get_json(host, FAST_PARTS["monitor"], creds, port, transport)}
    wanted = {k: v for k, v in {**FAST_PARTS, **(SLOW_PARTS if slow else {})}.items() if k != "monitor"}
    for name, path in wanted.items():
        try:
            parts[name] = await get_json(host, path, creds, port, transport)
        except AmpError:
            pass
    return parts
