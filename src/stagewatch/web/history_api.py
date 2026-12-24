"""Routes for the Admin "History files" card: see the recorded days, download chosen days as a file,
see the free disk space, and load such a file back in.  Admin only.

GET  /api/admin/history                    the recorded days and the disk figures
GET  /api/admin/history/download?days=...  the chosen days (YYYY-MM-DD, comma separated) as one file
POST /api/admin/history/upload             a history file in the request body; it is checked and kept aside
POST /api/admin/history/load?token=...     copy the checked file's new days into the history
POST /api/admin/history/discard?token=...  throw a checked file away without loading it

Nothing here deletes history.  Errors use fixed wording and never repeat what was sent.  One copy,
download or load runs at a time.
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from ..core import history_files as hf
from ..core.hub import LOW_DISK_BYTES
from ..core.report.query import open_readonly

log = logging.getLogger("stagewatch.history")

UPLOAD_PATH = "/api/admin/history/upload"
UPLOAD_BODY_LIMIT = hf.MAX_UPLOAD_BYTES + 1024
STATUS = {"no_database": 503, "damaged": 422, "no_days": 422, "bad_day": 422, "too_many_days": 422,
          "no_such_day": 404, "no_space": 507, "busy": 429, "too_big": 413, "not_history": 422, "newer": 422,
          "unsafe": 422, "bad_values": 422, "expired": 410, "nothing_new": 200, "failed": 500}
HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}


def fail(code: str) -> HTTPException:
    return HTTPException(STATUS.get(code, 422), hf.MESSAGES.get(code, hf.MESSAGES["failed"]))


def file_name(days: list[str]) -> str:
    span = days[0] if len(days) == 1 else f"{days[0]}-to-{days[-1]}" if len(days) > 1 else "days"
    return f"stagewatch-history-{span}.sqlite3"


def register(app: FastAPI, hub, admin_deps: list) -> None:
    lock = asyncio.Lock()
    data_dir = Path(hub.data_dir)

    def free_bytes() -> int:
        try:
            return int(hub._disk_free(data_dir))
        except OSError:
            return 1 << 62          # cannot tell: the copy itself will fail cleanly if the disk is full

    def read_days():
        conn = open_readonly(hub.recorder.path, 60.0)
        try:
            return hf.list_days(conn, hub.config.site)
        finally:
            conn.close()

    @app.get("/api/admin/history", dependencies=admin_deps)
    async def history_days():
        hub.recorder.flush()
        try:
            days = await asyncio.to_thread(read_days)
        except hf.HistoryFileError as e:
            raise fail(e.code) from None
        except Exception as e:  # noqa: BLE001
            log.warning("history list failed (%s)", type(e).__name__)
            raise HTTPException(503, hf.MESSAGES["damaged"]) from None
        disk = hf.disk_info(data_dir, hub.recorder.path, len(days), LOW_DISK_BYTES, free_bytes())
        current = hub.recorder.current_show().get("day")
        return {"days": [{"day": d["day"], "shows": [s["name"] for s in d["shows"]], "started": d["started"],
                          "ended": d["ended"], "readings": d["readings"], "bytes": d["bytes"],
                          "current": d["ended"] is None or d["day"] == current} for d in days],
                "disk": disk, "max_days": hf.MAX_DAYS, "max_upload": hf.MAX_UPLOAD_BYTES}

    def _build(days: list[str], dest: Path) -> dict:
        return hf.export_days(hub.recorder.path, hub.config.site, days, dest)

    @app.get("/api/admin/history/download", dependencies=admin_deps)
    async def history_download(days: str = Query("", max_length=1000)):
        try:
            wanted = hf.parse_days(days)
        except hf.HistoryFileError as e:
            raise fail(e.code) from None
        if lock.locked():
            raise fail("busy")
        async with lock:
            await asyncio.to_thread(hf.clean_transfer_dir, data_dir)
            hub.recorder.flush()
            try:
                listed = {d["day"]: d for d in await asyncio.to_thread(read_days)}
                if not set(wanted) <= set(listed):
                    raise fail("no_such_day")
                hf.need_space(free_bytes(), sum(listed[d]["bytes"] for d in wanted))
                dest = hf.transfer_dir(data_dir) / f"out-{hf.new_token()}.sqlite3"
                t0 = time.monotonic()
                try:
                    await asyncio.to_thread(_build, wanted, dest)
                except BaseException:
                    dest.unlink(missing_ok=True)
                    raise
            except hf.HistoryFileError as e:
                raise fail(e.code) from None
            except HTTPException:
                raise
            except OSError as e:
                log.warning("history file could not be made (%s)", type(e).__name__)
                raise fail("no_space") from None
            except Exception as e:  # noqa: BLE001
                log.warning("history file could not be made (%s)", type(e).__name__)
                raise fail("failed") from None
            log.info("history file made: %d day(s), %.1f s", len(wanted), time.monotonic() - t0)
        return FileResponse(dest, media_type="application/octet-stream", filename=file_name(wanted), headers=HEADERS,
                            background=BackgroundTask(lambda: dest.unlink(missing_ok=True)))

    @app.post(UPLOAD_PATH, dependencies=admin_deps)
    async def history_upload(request: Request):
        if lock.locked():
            raise fail("busy")
        async with lock:
            await asyncio.to_thread(hf.clean_transfer_dir, data_dir)
            declared = request.headers.get("content-length")
            cap = min(hf.MAX_UPLOAD_BYTES, max(free_bytes() - 2 * hf.MARGIN_BYTES, 0) // 2)
            if declared and declared.isdigit() and int(declared) > cap:
                raise fail("no_space" if cap < hf.MAX_UPLOAD_BYTES else "too_big")
            token = hf.new_token()
            dest = hf.transfer_dir(data_dir) / f"in-{token}.sqlite3"
            got = 0
            try:
                with open(dest, "wb") as f:
                    async for chunk in request.stream():
                        got += len(chunk)
                        if got > cap:
                            raise fail("no_space" if cap < hf.MAX_UPLOAD_BYTES else "too_big")
                        await asyncio.to_thread(f.write, chunk)
                if not got:
                    raise fail("not_history")
                info = await asyncio.to_thread(hf.check_file, dest)
            except HTTPException:
                dest.unlink(missing_ok=True)
                raise
            except hf.HistoryFileError as e:
                dest.unlink(missing_ok=True)
                raise fail(e.code) from None
            except OSError:
                dest.unlink(missing_ok=True)
                raise fail("no_space") from None
            except Exception as e:  # noqa: BLE001
                dest.unlink(missing_ok=True)
                log.warning("history upload failed (%s)", type(e).__name__)
                raise fail("failed") from None
        existing = {(s["name"], round(s["started"])) for s in await asyncio.to_thread(_existing)}
        new = [s for s in info["shows"] if (s["name"], round(s["started"])) not in existing]
        return {"token": token, "shows": len(info["shows"]), "new_shows": len(new), "readings": info["readings"],
                "days": info["days"], "bytes": got, "new_names": [s["name"] for s in new][:20]}

    def _existing():
        conn = open_readonly(hub.recorder.path, 60.0)
        try:
            return [{"name": r[0], "started": r[1]} for r in conn.execute("SELECT name, started FROM shows")]
        finally:
            conn.close()

    def _path_for(token: str) -> Path:
        if not hf.TOKEN_RE.fullmatch(token or ""):
            raise fail("expired")
        p = data_dir / hf.TRANSFER_DIR / f"in-{token}.sqlite3"
        if not p.is_file():
            raise fail("expired")
        return p

    @app.post("/api/admin/history/discard", dependencies=admin_deps)
    async def history_discard(token: str = Query("", max_length=40)):
        _path_for(token).unlink(missing_ok=True)
        return {"ok": True}

    @app.post("/api/admin/history/load", dependencies=admin_deps)
    async def history_load(token: str = Query("", max_length=40)):
        path = _path_for(token)
        if lock.locked():
            raise fail("busy")
        async with lock:
            free = free_bytes()
            try:
                hf.need_space(free, path.stat().st_size)
                result = await asyncio.to_thread(hf.apply_file, path, hub.recorder.path, hub.config.site)
            except hf.HistoryFileError as e:
                raise fail(e.code) from None
            except OSError:
                raise fail("no_space") from None
            except Exception as e:  # noqa: BLE001
                log.warning("history load failed (%s)", type(e).__name__)
                raise fail("failed") from None
            finally:
                path.unlink(missing_ok=True)
        if result["added"]:
            hub.add_marker(f"History loaded from a file: {result['added']} show day(s)", "hub")
            hub.bus.publish("config", None)
        log.info("history file loaded: %d added, %d already here", result["added"], result["skipped"])
        return {"ok": True, **result}
