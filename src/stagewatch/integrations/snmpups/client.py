"""Read-only SNMP client for an APC UPS network card: v1, v2c and v3, GET only.

It never builds a SET, trap or any write. ``poll`` returns the raw values by OID name (absent = not
answered) or raises ``UpsError`` with fixed text that never holds an address, community string or key.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass

from .oids import profile

AUTH_PROTOCOLS = ("none", "md5", "sha", "sha224", "sha256", "sha384", "sha512")
PRIV_PROTOCOLS = ("none", "des", "aes128", "aes192", "aes256")
VERSIONS = ("1", "2c", "3")
CHUNK = 8


class UpsError(Exception):
    """Fixed, crew-safe text."""


@dataclass(frozen=True)
class SnmpAuth:
    version: str = "2c"
    community: str = "public"           # v1, v2c
    user: str = ""                      # v3
    auth_protocol: str = "sha"
    auth_key: str = ""
    priv_protocol: str = "aes128"
    priv_key: str = ""

    def validate(self) -> None:
        if self.version not in VERSIONS:
            raise UpsError("Unknown SNMP version")
        if self.version == "3":
            if not self.user:
                raise UpsError("SNMPv3 needs a user name")
            if self.auth_protocol not in AUTH_PROTOCOLS or self.priv_protocol not in PRIV_PROTOCOLS:
                raise UpsError("Unknown SNMPv3 protocol")
            if self.priv_protocol != "none" and self.auth_protocol == "none":
                raise UpsError("SNMPv3 encryption needs authentication")
            if self.auth_protocol != "none" and len(self.auth_key) < 8:
                raise UpsError("SNMPv3 authentication key is too short (8 characters or more)")
            if self.priv_protocol != "none" and len(self.priv_key) < 8:
                raise UpsError("SNMPv3 encryption key is too short (8 characters or more)")
        elif not self.community:
            raise UpsError("Community string is empty")


def is_private(host: str) -> bool:
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_link_local


def _hl():
    import pysnmp.hlapi.v3arch.asyncio as hl   # imported late: only needed when a UPS is configured
    return hl


def build_auth(a: SnmpAuth):
    a.validate()
    hl = _hl()
    if a.version in ("1", "2c"):
        return hl.CommunityData(a.community, mpModel=0 if a.version == "1" else 1)
    auth = {"none": hl.usmNoAuthProtocol, "md5": hl.usmHMACMD5AuthProtocol, "sha": hl.usmHMACSHAAuthProtocol,
            "sha224": hl.usmHMAC128SHA224AuthProtocol, "sha256": hl.usmHMAC192SHA256AuthProtocol,
            "sha384": hl.usmHMAC256SHA384AuthProtocol, "sha512": hl.usmHMAC384SHA512AuthProtocol}[a.auth_protocol]
    priv = {"none": hl.usmNoPrivProtocol, "des": hl.usmDESPrivProtocol, "aes128": hl.usmAesCfb128Protocol,
            "aes192": hl.usmAesCfb192Protocol, "aes256": hl.usmAesCfb256Protocol}[a.priv_protocol]
    return hl.UsmUserData(
        a.user,
        authKey=a.auth_key if a.auth_protocol != "none" else None,
        privKey=a.priv_key if a.priv_protocol != "none" else None,
        authProtocol=auth, privProtocol=priv,
    )


def _value(v):
    """A pysnmp value to a plain Python one; None for the 'no such object' markers."""
    name = type(v).__name__
    if name in ("NoSuchObject", "NoSuchInstance", "EndOfMibView"):
        return None
    if hasattr(v, "asOctets"):
        return bytes(v.asOctets())
    try:
        return int(v)
    except (TypeError, ValueError):
        return str(v)


async def poll(host: str, auth: SnmpAuth, make: str = "apc", port: int = 161, timeout: float = 3.0,
               retries: int = 1, engine=None) -> dict[str, object]:
    """The raw answers by OID name of ``make``'s profile (``apc``, ``rfc1628`` or ``eaton``)."""
    try:
        table = profile(make)
    except ValueError:
        raise UpsError("Unknown UPS make") from None
    if not is_private(host):
        raise UpsError("Use a private network address")
    hl = _hl()
    data = build_auth(auth)
    own = engine is None
    engine = engine or hl.SnmpEngine()
    try:
        target = await hl.UdpTransportTarget.create((host, port), timeout=timeout, retries=retries)
        pending = list(table)
        raw: dict[str, object] = {}
        asked = 0
        while pending and asked < 60:
            batch, pending = pending[:CHUNK], pending[CHUNK:]
            while batch and asked < 60:
                asked += 1
                err, status, index, binds = await hl.get_cmd(
                    engine, data, target, hl.ContextData(),
                    *[hl.ObjectType(hl.ObjectIdentity(o.oid)) for o in batch])
                if err:
                    raise UpsError("No answer from the UPS card")
                if status:
                    # v1 fails the whole request on one missing object: drop that one and ask again
                    if 1 <= int(index) <= len(batch) and int(status) == 2:
                        batch.pop(int(index) - 1)
                        continue
                    raise UpsError("The UPS card refused the request")
                for o, b in zip(batch, binds):
                    v = _value(b[1])
                    if v is not None:
                        raw[o.name] = v
                break
        return raw
    except UpsError:
        raise
    except Exception:
        raise UpsError("Could not read the UPS card") from None
    finally:
        if own:
            try:
                engine.close_dispatcher()
            except Exception:
                pass


async def poll_auto(host: str, auth: SnmpAuth, **kw) -> tuple[str, dict[str, object]]:
    """Try the standard MIB, then APC's: returns (make, raw) for the first that gives a status or a
    battery reading. Raises ``UpsError`` if neither does."""
    last: UpsError | None = None
    for make in ("rfc1628", "apc"):
        try:
            raw = await poll(host, auth, make=make, **kw)
        except UpsError as e:
            last = e
            continue
        if any(k in raw for k in ("output_status", "battery_pct")):
            return make, raw
    raise last or UpsError("No usable UPS readings from this card")
