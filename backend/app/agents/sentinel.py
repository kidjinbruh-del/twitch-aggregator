"""A5 «Часовой» — real-time sentinel.

While any tracked channel is live, runs lightweight detectors on a sliding
window and pushes `agent_flag` events to the WebSocket hub:
  - message burst   : chat velocity far above its own recent norm
  - silent jump     : viewers jumped in 15 min without chat growth
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from sqlalchemy import select, func

from app.database import AsyncSessionLocal
from app.logger import log
from app.models import ChatMessage, OnlineSnapshot, Streamer
from app.ws_hub import hub


class Sentinel:
    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._running = False
        self._last_flags: dict[str, float] = {}   # dedupe: kind:sid -> ts

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._loop())
        log.info("Sentinel started")

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    def _recently_flagged(self, key: str, cooldown_s: int = 600) -> bool:
        now = datetime.utcnow().timestamp()
        last = self._last_flags.get(key, 0)
        if now - last < cooldown_s:
            return True
        self._last_flags[key] = now
        # opportunistic prune
        if len(self._last_flags) > 500:
            cutoff = now - 7200
            self._last_flags = {k: v for k, v in self._last_flags.items() if v >= cutoff}
        return False

    async def _loop(self) -> None:
        while self._running:
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("Sentinel tick failed: %s", exc)
            await asyncio.sleep(60)

    async def _live_ids(self) -> list[int]:
        async with AsyncSessionLocal() as db:
            res = await db.execute(
                select(Streamer.id).where(Streamer.is_tracked.is_(True), Streamer.is_live.is_(True))
            )
            return [r[0] for r in res.all()]

    async def _tick(self) -> None:
        live = await self._live_ids()
        if not live:
            return

        now = datetime.utcnow()
        async with AsyncSessionLocal() as db:
            for sid in live[:8]:   # bounded work per tick
                login_res = await db.execute(select(Streamer.login).where(Streamer.id == sid))
                row = login_res.first()
                login = row[0] if row else str(sid)

                # --- chat burst ---
                m2 = (
                    await db.execute(
                        select(func.count(ChatMessage.id)).where(
                            ChatMessage.streamer_id == sid,
                            ChatMessage.timestamp >= now - timedelta(minutes=2),
                        )
                    )
                ).scalar() or 0
                m12 = (
                    await db.execute(
                        select(func.count(ChatMessage.id)).where(
                            ChatMessage.streamer_id == sid,
                            ChatMessage.timestamp >= now - timedelta(minutes=14),
                            ChatMessage.timestamp <= now - timedelta(minutes=2),
                        )
                    )
                ).scalar() or 0
                base_rate = m12 / 12.0
                burst_rate = m2 / 2.0
                key = f"burst:{sid}"
                if base_rate > 3 and burst_rate > base_rate * 6 and m2 > 80 \
                        and not self._recently_flagged(key):
                    await hub.broadcast("agent_flag", {
                        "agent": "sentinel", "kind": "burst",
                        "streamer_id": sid, "streamer_login": login,
                        "detail": f"Всплеск чата: {m2} сообщений за 2 мин "
                                  f"(норма ~{base_rate:.0f}/мин)",
                        "ts": now.isoformat(),
                    })

                # --- silent viewer jump ---
                snaps = (
                    await db.execute(
                        select(OnlineSnapshot.timestamp, OnlineSnapshot.viewers)
                        .where(OnlineSnapshot.streamer_id == sid,
                               OnlineSnapshot.timestamp >= now - timedelta(minutes=16))
                        .order_by(OnlineSnapshot.timestamp)
                    )
                ).all()
                if len(snaps) >= 3:
                    old_v = snaps[0][1]
                    new_t, new_v = snaps[-1]
                    dt_min = (new_t - snaps[0][0]).total_seconds() / 60
                    growth = new_v - old_v
                    msgs = (
                        await db.execute(
                            select(func.count(ChatMessage.id)).where(
                                ChatMessage.streamer_id == sid,
                                ChatMessage.timestamp >= snaps[0][0],
                            )
                        )
                    ).scalar() or 0
                    mpn = msgs / growth if growth > 0 else None
                    key = f"jump:{sid}"
                    if (old_v >= 100 and growth >= max(100, old_v * 0.15)
                            and dt_min >= 8 and mpn is not None and mpn < 0.02
                            and not self._recently_flagged(key)):
                        await hub.broadcast("agent_flag", {
                            "agent": "sentinel", "kind": "silent_jump",
                            "streamer_id": sid, "streamer_login": login,
                            "detail": f"+{growth} зрителей за {dt_min:.0f} мин "
                                      f"при {msgs} сообщениях — приток «немых»",
                            "ts": now.isoformat(),
                        })


# Singleton
sentinel = Sentinel()
