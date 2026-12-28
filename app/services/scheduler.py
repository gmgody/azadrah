"""Background engine: refresh the config inventory every N seconds (default 60).

The loop never dies: any exception is logged and the next tick runs anyway.
The refresh itself is blocking (HTTP fetch + TCP probes), so it runs in a worker
thread to keep the event loop free for requests.
"""
from __future__ import annotations

import asyncio
import logging

from ..config import settings
from ..db import session_scope
from . import inventory, ops

log = logging.getLogger("azadrah.scheduler")


class Scheduler:
    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self.cycles = 0
        self.paused = False

    @property
    def alive(self) -> bool:
        return self._task is not None and not self._task.done()

    async def start(self) -> None:
        if self.alive:
            return
        self._task = asyncio.create_task(self._loop(), name="azadrah-inventory")
        log.info("scheduler started (every %ss)", settings.refresh_seconds)

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except (asyncio.CancelledError, Exception):     # noqa: BLE001
            pass
        self._task = None
        log.info("scheduler stopped")

    async def _loop(self) -> None:
        await asyncio.sleep(2)                          # let the server start first
        while True:
            if not self.paused:
                try:
                    summary = await asyncio.to_thread(self._cycle)
                    self.cycles += 1
                    if summary.get("approved") or summary.get("retired") or summary.get("errors"):
                        log.info("cycle %s: %s", self.cycles, summary)
                except Exception:                       # noqa: BLE001 - loop must survive
                    log.exception("inventory cycle crashed")
                else:
                    if ops.public_url():
                        try:
                            ops.register_self()
                            await asyncio.to_thread(ops.publish_pages)
                        except Exception:               # noqa: BLE001
                            log.exception("announce failed")
            await asyncio.sleep(max(10, settings.refresh_seconds))

    @staticmethod
    def _cycle() -> dict:
        with session_scope() as db:
            return inventory.refresh_all(db)


scheduler = Scheduler()
