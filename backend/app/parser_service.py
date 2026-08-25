"""Background parser service.

Periodically polls each tracked streamer's status via the public GraphQL
endpoint, manages stream sessions, records online snapshots, and broadcasts
live-status changes over the WebSocket hub. Also starts/stops the IRC chat
parser for live channels.
"""
from __future__ import annotations

import asyncio
import statistics
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, func, and_

from app.chat_parser import chat_parser
from app.database import AsyncSessionLocal
from app.logger import log
from app.models import (
    ChatMessage,
    ChatEvent,
    OnlineSnapshot,
    StreamSession,
    StreamTag,
    Streamer,
)
from app.twitch_client import twitch, TwitchError
from app.ws_hub import hub


def _parse_ts(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        # Twitch returns ISO 8601 e.g. 2024-01-01T12:00:00Z
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).replace(tzinfo=None)
    except (ValueError, TypeError):
        return None


class ParserService:
    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._running = False
        # track per-streamer next-poll times
        self._next_poll: dict[int, float] = {}

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._loop())
        # Re-join chats of channels that are already live (e.g. after restart,
        # when the stale is_live flag in DB is still True).
        try:
            async with AsyncSessionLocal() as db:
                res = await db.execute(
                    select(Streamer).where(Streamer.is_tracked.is_(True), Streamer.is_live.is_(True))
                )
                for s in res.scalars().all():
                    await chat_parser.join(s.login)
        except Exception as exc:
            log.warning("Chat re-join on startup failed: %s", exc)
        log.info("Parser service started")

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        await chat_parser.stop()
        await twitch.close()
        log.info("Parser service stopped")

    # ------------------------------------------------------------------
    # Main loop
    # ------------------------------------------------------------------
    async def _loop(self) -> None:
        while self._running:
            try:
                await self._tick()
            except Exception as exc:
                log.exception("Parser loop error: %s", exc)
            await asyncio.sleep(5)  # scheduler granularity

    async def _tick(self) -> None:
        now = asyncio.get_event_loop().time()
        async with AsyncSessionLocal() as db:
            res = await db.execute(
                select(Streamer).where(Streamer.is_tracked.is_(True), Streamer.is_paused.is_(False))
            )
            streamers = list(res.scalars().all())

        for s in streamers:
            nxt = self._next_poll.get(s.id, 0)
            if now < nxt:
                continue
            # schedule next poll
            self._next_poll[s.id] = now + max(30, s.poll_interval or 60)
            # poll in background to avoid blocking the loop
            asyncio.create_task(self._poll_streamer(s.id, s.login))

    # ------------------------------------------------------------------
    # Poll a single streamer
    # ------------------------------------------------------------------
    async def _poll_streamer(self, streamer_id: int, login: str) -> None:
        try:
            info = await twitch.get_channel(login)
        except TwitchError as exc:
            log.warning("Poll failed for %s: %s", login, exc)
            return
        except Exception as exc:
            log.exception("Unexpected error polling %s: %s", login, exc)
            return
        if not info:
            log.warning("No data for %s (channel may not exist)", login)
            return

        await self._apply_status(streamer_id, info)

    async def _apply_status(self, streamer_id: int, info: dict[str, Any]) -> None:
        async with AsyncSessionLocal() as db:
            streamer = await db.get(Streamer, streamer_id)
            if not streamer:
                return

            was_live = streamer.is_live
            now = datetime.utcnow()

            # update profile fields
            streamer.display_name = info.get("display_name") or streamer.display_name
            streamer.description = info.get("description", "") or streamer.description
            streamer.profile_image_url = info.get("profile_image_url", "") or streamer.profile_image_url
            streamer.offline_image_url = info.get("offline_image_url", "") or streamer.offline_image_url
            streamer.broadcaster_type = info.get("broadcaster_type", "") or streamer.broadcaster_type
            streamer.last_checked_at = now

            is_live = info.get("is_live", False)
            streamer.is_live = is_live

            if is_live:
                streamer.current_viewers = info.get("viewers", 0)
                streamer.current_game_id = info.get("game_id", "")
                streamer.current_game_name = info.get("game_name", "")
                streamer.current_stream_title = info.get("title", "")
                streamer.language = info.get("language", "")
                streamer.is_mature = info.get("is_mature", False)
                started = _parse_ts(info.get("started_at"))
                streamer.current_started_at = started
                streamer.last_live_at = now

                # ensure an open session exists
                session = await self._get_or_create_session(db, streamer, info, started)
                # record snapshot
                snap = OnlineSnapshot(
                    session_id=session.id,
                    streamer_id=streamer.id,
                    timestamp=now,
                    viewers=streamer.current_viewers,
                )
                db.add(snap)
                # update session peak
                if streamer.current_viewers > session.peak_viewers:
                    session.peak_viewers = streamer.current_viewers

                # join chat if newly live, or if the listener died (restart)
                if not was_live or not chat_parser.is_joined(streamer.login):
                    await chat_parser.join(streamer.login)
                    await hub.broadcast(
                        "stream_live",
                        {
                            "streamer_id": streamer.id,
                            "login": streamer.login,
                            "display_name": streamer.display_name,
                            "game": streamer.current_game_name,
                            "title": streamer.current_stream_title,
                            "viewers": streamer.current_viewers,
                        },
                    )
                    log.info("LIVE: %s (%s) — %d viewers", streamer.login, streamer.current_game_name, streamer.current_viewers)
                else:
                    # periodic status update
                    await hub.broadcast(
                        "stream_update",
                        {
                            "streamer_id": streamer.id,
                            "login": streamer.login,
                            "viewers": streamer.current_viewers,
                            "game": streamer.current_game_name,
                        },
                    )
            else:
                # went offline -> close session
                if was_live:
                    await self._close_open_sessions(db, streamer.id)
                    streamer.current_viewers = 0
                    streamer.current_started_at = None
                    await chat_parser.leave(streamer.login)
                    await hub.broadcast(
                        "stream_offline",
                        {"streamer_id": streamer.id, "login": streamer.login},
                    )
                    log.info("OFFLINE: %s", streamer.login)

            await db.commit()

    # ------------------------------------------------------------------
    # Session management
    # ------------------------------------------------------------------
    async def _get_or_create_session(
        self, db, streamer: Streamer, info: dict[str, Any], started: datetime | None
    ) -> StreamSession:
        # find an open session for this streamer
        res = await db.execute(
            select(StreamSession)
            .where(StreamSession.streamer_id == streamer.id, StreamSession.ended_at.is_(None))
            .order_by(StreamSession.started_at.desc())
            .limit(1)
        )
        session = res.scalars().first()
        if session:
            # update mutable fields
            session.title = info.get("title", "") or session.title
            session.game_name = info.get("game_name", "") or session.game_name
            session.game_id = info.get("game_id", "") or session.game_id
            return session

        start_time = started or datetime.utcnow()
        session = StreamSession(
            streamer_id=streamer.id,
            twitch_stream_id=info.get("stream_id", ""),
            started_at=start_time,
            game_id=info.get("game_id", ""),
            game_name=info.get("game_name", ""),
            title=info.get("title", ""),
            language=info.get("language", ""),
            is_mature=info.get("is_mature", False),
        )
        db.add(session)
        await db.flush()
        # attach tags
        for tag_name in info.get("tags", []) or []:
            tag = await self._get_or_create_tag(db, tag_name)
            if tag not in session.tags:
                session.tags.append(tag)
        return session

    async def _close_open_sessions(self, db, streamer_id: int) -> None:
        res = await db.execute(
            select(StreamSession).where(
                StreamSession.streamer_id == streamer_id, StreamSession.ended_at.is_(None)
            )
        )
        for session in res.scalars().all():
            session.ended_at = datetime.utcnow()
            if session.started_at:
                session.duration_seconds = int((session.ended_at - session.started_at).total_seconds())
            # compute avg / median from snapshots
            snap_res = await db.execute(
                select(OnlineSnapshot.viewers)
                .where(OnlineSnapshot.session_id == session.id)
                .order_by(OnlineSnapshot.timestamp)
            )
            viewers = [r[0] for r in snap_res.all()]
            if viewers:
                session.avg_viewers = sum(viewers) / len(viewers)
                session.median_viewers = statistics.median(viewers)
                session.peak_viewers = max(session.peak_viewers, max(viewers))

    async def _get_or_create_tag(self, db, name: str) -> StreamTag:
        res = await db.execute(select(StreamTag).where(StreamTag.name == name))
        tag = res.scalars().first()
        if not tag:
            tag = StreamTag(name=name)
            db.add(tag)
            await db.flush()
        return tag

    # ------------------------------------------------------------------
    # Manual trigger (used by API to poll on demand)
    # ------------------------------------------------------------------
    def forget(self, streamer_id: int) -> None:
        """Remove the streamer from the poll schedule (on delete)."""
        self._next_poll.pop(streamer_id, None)

    async def poll_now(self, streamer_id: int) -> None:
        async with AsyncSessionLocal() as db:
            s = await db.get(Streamer, streamer_id)
            if not s:
                return
            login = s.login
        await self._poll_streamer(streamer_id, login)


# Singleton
parser_service = ParserService()