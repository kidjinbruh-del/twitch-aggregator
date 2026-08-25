"""Background maintenance daemon.

Two loops that remove the "manual labour" limitations of the system:

1. Enrichment loop  — continuously fills missing account metadata
   (registration date / avatar / bio) for every known viewer via the public
   GraphQL, politely paced on the slow lane. Adaptive backoff on failures.
2. Backfill loop    — periodically pulls recent chat history for ALL tracked
   channels from the BestLogs aggregator (zonian), repairing any gap caused
   by parser downtime. Dedupe makes repeat runs cheap.

Start/stop is wired into the app lifespan.
"""
from __future__ import annotations

import asyncio
from datetime import datetime

from sqlalchemy import select, func

from app.config import settings
from app.database import AsyncSessionLocal
from app.history_import import import_recent_messages
from app.logger import log
from app.models import ChatUser, Streamer
from app.twitch_client import twitch, parse_ts
from app.zonian_client import zonian


class MaintenanceService:
    def __init__(self) -> None:
        self._enrich_task: asyncio.Task | None = None
        self._backfill_task: asyncio.Task | None = None
        self._running = False
        self._failed: dict[str, int] = {}      # login -> failed lookup attempts
        self._enriched_total = 0
        self._not_found = 0

    # ------------------------------------------------------------------
    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._enrich_task = asyncio.create_task(self._enrichment_loop())
        self._backfill_task = asyncio.create_task(self._backfill_loop())
        log.info("Maintenance service started")

    async def stop(self) -> None:
        self._running = False
        for t in (self._enrich_task, self._backfill_task):
            if t:
                t.cancel()
                try:
                    await t
                except asyncio.CancelledError:
                    pass
        log.info("Maintenance service stopped (enriched %d profiles this run)", self._enriched_total)

    # ------------------------------------------------------------------
    # Loop 1: profile enrichment
    # ------------------------------------------------------------------
    async def _pick_batch(self, size: int = 18) -> list[ChatUser]:
        # Random sampling instead of "top by messages": heavy hitters with no
        # date are often banned/deleted logins that would dominate the queue
        # and stall progress for everyone else.
        async with AsyncSessionLocal() as db:
            res = await db.execute(
                select(ChatUser)
                .where(
                    ChatUser.account_created_at.is_(None),
                    ChatUser.total_messages > 0,
                    ~ChatUser.login.in_(self._failed.keys()),
                )
                .order_by(func.random())
                .limit(size)
            )
            return res.scalars().all()

    async def _enrich_one(self, u: ChatUser) -> bool:
        """Returns True when profile got enriched."""
        try:
            info = await twitch.get_user_info(u.login, lane="bulk")
        except Exception:
            await asyncio.sleep(1.5)
            raise RuntimeError("network")   # caller adjusts transport pace
        if not info or info.get("twitch_id") != u.twitch_user_id:
            # banned / deleted / renamed: remember so we stop retrying
            self._failed[u.login] = self._failed.get(u.login, 0) + 1
            self._not_found += 1
            return False
        created = info.get("account_created_at")
        async with AsyncSessionLocal() as db:
            cu = await db.get(ChatUser, u.id)
            if not cu or cu.account_created_at:
                return False
            if created:
                cu.account_created_at = parse_ts(created)
            cu.profile_image_url = info.get("profile_image_url", "") or cu.profile_image_url
            cu.bio = info.get("bio", "") or cu.bio
            await db.commit()
        self._enriched_total += 1
        return True

    async def _enrichment_loop(self) -> None:
        pace = 0.3   # fast-lane spacing; sequential caller => short queues
        while self._running:
            try:
                batch = await self._pick_batch()
                if not batch:
                    await asyncio.sleep(90)   # everything enriched (or failed twice)
                    continue
                sem = asyncio.Semaphore(6)
                async def _worker(user):
                    async with sem:
                        try:
                            return await self._enrich_one(user)
                        except RuntimeError:
                            return "err"
                results = await asyncio.gather(*(_worker(u) for u in batch))
                errs = sum(1 for r in results if r == "err")
                oks = sum(1 for r in results if r is True)
                misses = sum(1 for r in results if r is False)
                if errs:
                    pace = min(pace * 1.5, 6.0)       # transport trouble — back off
                elif oks >= misses:
                    pace = max(0.22, pace * 0.7)      # healthy — speed up gently
                else:
                    pace = min(pace * 1.2, 2.5)       # mostly stale logins
                await asyncio.sleep(pace)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("Enrichment loop error: %s", exc)
                await asyncio.sleep(15)

    # ------------------------------------------------------------------
    # Loop 2: external history backfill
    # ------------------------------------------------------------------
    async def _backfill_loop(self) -> None:
        first_pass = True
        while self._running:
            try:
                async with AsyncSessionLocal() as db:
                    res = await db.execute(
                        select(Streamer.id, Streamer.login).where(Streamer.is_tracked.is_(True))
                    )
                    channels = res.all()

                total_imported = 0
                for sid, login in channels:
                    msgs = await zonian.get_recent_messages(login, limit=1500)
                    if msgs:
                        async with AsyncSessionLocal() as db:
                            imported, _skipped = await import_recent_messages(db, sid, login, msgs)
                            total_imported += imported
                        if imported:
                            log.info("Backfill %s: +%d messages", login, imported)
                    await asyncio.sleep(6)   # be polite to the aggregator

                log.info("Backfill pass done: %d channels, +%d messages", len(channels), total_imported)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("Backfill loop error: %s", exc)

            # first pass shortly after boot, then every 6 hours
            await asyncio.sleep(30 if first_pass else 6 * 3600)
            first_pass = False


    # ------------------------------------------------------------------
    def status(self) -> dict:
        return {
            "running": self._running,
            "profiles_enriched_this_run": self._enriched_total,
            "failed_lookups_tracked": len(self._failed),
        }


# Singleton
maintenance = MaintenanceService()
