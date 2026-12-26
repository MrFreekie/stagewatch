"""Host-name lookups that cannot hold the event loop for long.

A blocking ``getaddrinfo`` for a name nobody answers (a ``.local`` laptop that is asleep, no resolver)
can take seconds. Sending code runs on the hub's one event loop, so a slow lookup would stop every
dashboard and alarm for that long, again on every send. ``Resolver`` runs each lookup in a worker
thread and waits at most ``wait_s`` for it. A good answer is kept for ``ttl_s`` and a failed or slow
lookup is remembered for ``fail_s``, so an unreachable name costs at most one short wait per
``fail_s`` instead of a long stall on every send. A lookup that outlasts the wait carries on in its
thread and its answer is used by the next send.
"""

from __future__ import annotations

import ipaddress
import socket
import threading
import time
from collections.abc import Callable


class Resolver:
    def __init__(self, wait_s: float = 0.3, ttl_s: float = 60.0, fail_s: float = 30.0,
                 lookup: Callable | None = None, clock: Callable[[], float] = time.monotonic) -> None:
        self.wait_s, self.ttl_s, self.fail_s = wait_s, ttl_s, fail_s
        self._lookup = lookup or self._getaddrinfo
        self._clock = clock
        self._lock = threading.Lock()
        self._done: dict[tuple[str, int], tuple[float, tuple | OSError]] = {}
        self._running: dict[tuple[str, int], threading.Event] = {}

    @staticmethod
    def _getaddrinfo(host: str, port: int) -> list:
        return socket.getaddrinfo(host, port, type=socket.SOCK_DGRAM)

    def resolve(self, host: str, port: int) -> tuple[int, tuple]:
        """-> (family, sockaddr) for a UDP send. Raises OSError (a lookup that failed, or has not
        answered within ``wait_s``) or ValueError (a name that cannot be looked up at all)."""
        try:
            ip = ipaddress.ip_address(host)       # an address needs no lookup
            return (socket.AF_INET6 if ip.version == 6 else socket.AF_INET), (str(ip), port)
        except ValueError:
            pass
        key = (host, port)
        now = self._clock()
        with self._lock:
            hit = self._done.get(key)
            if hit is not None and now < hit[0]:
                if isinstance(hit[1], OSError):
                    raise hit[1]
                return hit[1]
            ev = self._running.get(key)
            if ev is None:
                ev = self._running[key] = threading.Event()
                threading.Thread(target=self._work, args=(key, ev), daemon=True, name="dns-lookup").start()
        if not ev.wait(self.wait_s):
            slow = OSError("The name did not answer in time")
            with self._lock:
                if key in self._running:          # still looking: remember it, the answer replaces this
                    self._done[key] = (now + self.fail_s, slow)
            raise slow
        with self._lock:
            hit = self._done.get(key)
        if hit is None:
            raise OSError("The name could not be looked up")
        if isinstance(hit[1], OSError):
            raise hit[1]
        return hit[1]

    def _work(self, key: tuple[str, int], ev: threading.Event) -> None:
        try:
            infos = self._lookup(*key)
            family, _, _, _, addr = infos[0]
            result: tuple | OSError = (family, tuple(addr[:2]))
            ttl = self.ttl_s
        except (OSError, ValueError, IndexError) as exc:   # UnicodeError is a ValueError
            result, ttl = OSError(str(exc) or "Name lookup failed"), self.fail_s
        with self._lock:
            self._done[key] = (self._clock() + ttl, result)
            self._running.pop(key, None)
        ev.set()
