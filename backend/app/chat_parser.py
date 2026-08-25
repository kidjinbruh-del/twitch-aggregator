"""Twitch public IRC chat parser via WebSocket.

Connects to wss://irc-ws.chat.twitch.tv:443 as an anonymous user (justinfan12345)
and joins channels to archive chat messages, emotes, commands, moderation events,
and track users for bot detection.
"""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import websockets
from sqlalchemy import delete as sa_delete
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.config import settings
from app.database import AsyncSessionLocal
from app.logger import log
from app.models import (
    ChatMessage, ChatEvent, Command, EmoteUsage, Streamer, StreamSession,
    ChatUser, UserActivity,
    ChatPresence, ChurnEvent,
)
from app.twitch_client import twitch, parse_ts
from app.ws_hub import hub

# Anonymous nick required by Twitch for read-only IRC
ANON_NICK = "justinfan12345"

# Cap concurrent background profile-enrichment lookups so the backlog never
# floods the shared GraphQL rate limiter ahead of user-facing requests.
_ENRICH_SEMAPHORE = asyncio.Semaphore(3)

# IRC tag parser: @key=value;key=value;...
TAG_RE = re.compile(r"@([^ ]+) ")
# Emote tag format: emotes=25:0-4,12-16/1902:7-11
EMOTE_TAG_RE = re.compile(r"(\d+):([0-9,\-]+)")


def parse_irc_tags(raw: str) -> dict[str, str]:
    """Parse IRCv3 message tags into a dict."""
    tags: dict[str, str] = {}
    if not raw:
        return tags
    if raw.startswith("@"):
        raw = raw[1:]
    for pair in raw.split(";"):
        if "=" in pair:
            k, v = pair.split("=", 1)
            tags[k] = v.replace("\\s", " ").replace("\\:", ";").replace("\\n", "\n").replace("\\r", "\r")
        else:
            tags[pair] = ""
    return tags


def _emote_names_from_ranges(text: str, emote_tag: str) -> list[dict[str, Any]]:
    """Extract emote names from message text using the char ranges in the tag."""
    out: list[dict[str, Any]] = []
    if not emote_tag:
        return out
    for part in emote_tag.split("/"):
        if ":" not in part:
            continue
        emote_id, ranges = part.split(":", 1)
        names: set[str] = set()
        for r in ranges.split(","):
            if "-" in r:
                a, b = r.split("-", 1)
                try:
                    names.add(text[int(a) : int(b) + 1])
                except (ValueError, IndexError):
                    pass
        out.append({"id": emote_id, "name": next(iter(names), ""), "count": len(ranges.split(","))})
    return out


def _parse_badges(badges_tag: str) -> list[dict[str, str]]:
    """Parse badges tag: subscriber/12,premium/1 -> list of {name, version}."""
    out = []
    if not badges_tag:
        return out
    for pair in badges_tag.split(","):
        if "/" in pair:
            name, version = pair.split("/", 1)
            out.append({"name": name, "version": version})
    return out


class ChatParser:
    """Manages IRC WebSocket connections for live channels."""

    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task] = {}  # login -> task
        self._running = True
        self._msg_counter: dict[str, int] = {}  # login -> message count since last bot scan
        self._bot_scan_interval = 50  # run bot detection every N messages per channel
        self._enriched_users: set[str] = set()  # user_ids already sent to profile enrichment
        # Silent-lurker tracking (NAMES snapshots + join/part churn)
        self._names_buf: dict[str, list[str]] = {}  # login -> nicks of current snapshot
        self._churn: dict[str, dict[str, int]] = {}  # login -> {"joins": n, "parts": n}
        self._enrich_pending = 0  # in-flight profile lookups (backpressure)

    def is_joined(self, login: str) -> bool:
        """True if a live IRC listener task exists for the channel."""
        login = login.lower()
        return login in self._tasks and not self._tasks[login].done()

    async def join(self, login: str) -> None:
        """Start listening to a channel's chat (if not already)."""
        login = login.lower()
        if login in self._tasks and not self._tasks[login].done():
            return
        self._tasks[login] = asyncio.create_task(self._listen(login))
        self._msg_counter[login] = 0
        log.info("Chat parser joined #%s", login)

    async def leave(self, login: str) -> None:
        """Stop listening to a channel."""
        login = login.lower()
        task = self._tasks.pop(login, None)
        self._msg_counter.pop(login, None)
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        # Persist whatever NAMES/churn data is still buffered
        await self._flush_presence(login)
        log.info("Chat parser left #%s", login)

    async def _listen(self, login: str) -> None:
        """Persistent IRC connection loop with reconnect."""
        backoff = 2
        while self._running:
            try:
                await self._connect_and_read(login)
                # Clean close by the server — still wait before reconnecting,
                # otherwise a flaky socket causes a tight connect loop.
                backoff = 2
                if self._running:
                    await asyncio.sleep(backoff)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                log.warning("Chat parser #%s disconnected: %s — reconnect in %ds", login, exc, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)

    async def _connect_and_read(self, login: str) -> None:
        uri = settings.irc_ws_url
        async with websockets.connect(uri, ping_interval=20, close_timeout=10) as ws:
            # membership cap is REQUIRED or Twitch never sends the userlist
            # (353/366 NAMES replies) nor JOIN/PART churn events.
            await ws.send("CAP REQ :twitch.tv/tags twitch.tv/commands twitch.tv/membership")
            if settings.irc_oauth_token and settings.irc_nick:
                # Authenticated session: Twitch returns the real chat roster
                # (silent lurkers) to logged-in users, unlike justinfan.
                await ws.send(f"PASS oauth:{settings.irc_oauth_token}")
                await ws.send(f"NICK {settings.irc_nick}")
                log.info("IRC authenticated as %s", settings.irc_nick)
            else:
                await ws.send(f"NICK {ANON_NICK}")
            await ws.send(f"JOIN #{login}")
            log.info("IRC connected to #%s", login)

            # Twitch sends the full userlist once right after JOIN; the loop
            # below re-requests it periodically so silent lurkers are tracked.
            names_task = asyncio.create_task(self._names_loop(ws, login))
            try:
                async for raw in ws:
                    if not self._running:
                        break
                    # Twitch requires an IRC-level PONG reply or it drops the
                    # connection after ~5 minutes of silence.
                    if raw.startswith("PING"):
                        await ws.send("PONG :tmi.twitch.tv")
                        continue
                    await self._handle_line(raw, login)
            finally:
                names_task.cancel()

    async def _names_loop(self, ws, login: str) -> None:
        """Re-request the chat userlist every presence_interval seconds."""
        interval = max(60, settings.presence_interval)
        while True:
            await asyncio.sleep(interval)
            try:
                await ws.send(f"NAMES #{login}")
            except Exception:
                break

    async def _handle_line(self, raw: str, login: str) -> None:
        raw = raw.strip("\r\n")
        if not raw:
            return

        tags: dict[str, str] = {}
        m = TAG_RE.match(raw)
        if m:
            tags = parse_irc_tags(m.group(1))
            raw = raw[m.end():]

        if " PRIVMSG " in raw:
            await self._handle_privmsg(raw, tags, login)
        elif " CLEARCHAT " in raw:
            await self._handle_clearchat(raw, tags, login)
        elif " CLEARMSG " in raw:
            pass
        elif " USERNOTICE " in raw:
            await self._handle_usernotice(raw, tags, login)
        elif " 353 " in raw:
            self._on_names_line(raw, login)
        elif " 366 " in raw:
            asyncio.create_task(self._flush_presence(login))
        elif " JOIN " in raw:
            self._count_churn(raw, login, "joins")
        elif " PART " in raw:
            self._count_churn(raw, login, "parts")

    # ------------------------------------------------------------------
    # Presence (silent lurkers) tracking
    # ------------------------------------------------------------------
    def _on_names_line(self, raw: str, login: str) -> None:
        """353 line: `:host 353 me = #channel :nick1 nick2 ...`"""
        try:
            nicks_part = raw.rsplit(" :", 1)[1]
        except IndexError:
            return
        buf = self._names_buf.setdefault(login, [])
        for nick in nicks_part.split():
            if nick and nick != ANON_NICK and nick != settings.irc_nick.lower():
                buf.append(nick)

    def _count_churn(self, raw: str, login: str, kind: str) -> None:
        """JOIN/PART lines after tag-strip: `:nick!user@host JOIN #channel`."""
        nick = raw.split(" ", 1)[0].lstrip(":").split("!", 1)[0]
        if not nick or nick == ANON_NICK:
            return
        counters = self._churn.setdefault(login, {"joins": 0, "parts": 0})
        counters[kind] = counters.get(kind, 0) + 1

    async def _flush_presence(self, login: str) -> None:
        """Persist one NAMES snapshot + churn counters to the DB."""
        logins = self._names_buf.pop(login, [])
        churn = self._churn.pop(login, {"joins": 0, "parts": 0})
        if not logins and not churn["joins"] and not churn["parts"]:
            return

        now = datetime.utcnow()
        minute = now.replace(second=0, microsecond=0)

        # dedupe while preserving order
        seen: set[str] = set()
        unique_logins = [n for n in logins if not (n in seen or seen.add(n))]

        try:
            async with AsyncSessionLocal() as db:
                sid = await self._streamer_db_id(db, login)
                if not sid:
                    return
                session_id = await self._current_session_id(db, sid)
                if session_id is not None and unique_logins:
                    rows = [
                        {
                            "streamer_id": sid,
                            "session_id": session_id,
                            "login": n,
                            "first_seen": now,
                            "last_seen": now,
                            "samples": 1,
                        }
                        for n in unique_logins
                    ]
                    for i in range(0, len(rows), 2000):
                        chunk = rows[i : i + 2000]
                        stmt = sqlite_insert(ChatPresence).values(chunk)
                        stmt = stmt.on_conflict_do_update(
                            index_elements=["streamer_id", "session_id", "login"],
                            set_={
                                "last_seen": stmt.excluded.last_seen,
                                "samples": ChatPresence.samples + 1,
                            },
                        )
                        await db.execute(stmt)

                if churn["joins"] or churn["parts"] or unique_logins:
                    cstmt = sqlite_insert(ChurnEvent).values(
                        streamer_id=sid,
                        minute=minute,
                        joins=churn["joins"],
                        parts=churn["parts"],
                        snapshot_size=len(unique_logins),
                    )
                    cstmt = cstmt.on_conflict_do_update(
                        index_elements=["streamer_id", "minute"],
                        set_={
                            "joins": ChurnEvent.joins + churn["joins"],
                            "parts": ChurnEvent.parts + churn["parts"],
                            "snapshot_size": len(unique_logins),
                        },
                    )
                    await db.execute(cstmt)

                # Retention: occasionally purge presence history beyond the
                # configured horizon so local SQLite stays lean.
                import random as _random
                if _random.random() < 0.02:
                    cutoff = now - timedelta(days=settings.presence_retention_days)
                    await db.execute(
                        sa_delete(ChatPresence).where(ChatPresence.last_seen < cutoff)
                    )
                    await db.execute(sa_delete(ChurnEvent).where(ChurnEvent.minute < cutoff))

                await db.commit()
        except Exception as exc:
            log.warning("Presence flush #%s failed: %s", login, exc)
            return

        await hub.broadcast(
            "presence_snapshot",
            {"streamer_id": sid, "streamer_login": login, "size": len(unique_logins),
             "joins": churn["joins"], "parts": churn["parts"]},
        )
        log.debug("Presence #%s: %d users (+%d/-%d)", login, len(unique_logins), churn["joins"], churn["parts"])

    # ------------------------------------------------------------------
    # Message handlers
    # ------------------------------------------------------------------
    async def _handle_privmsg(self, raw: str, tags: dict[str, str], login: str) -> None:
        try:
            prefix, rest = raw.split(" PRIVMSG ", 1)
            target, text = rest.split(" :", 1)
        except ValueError:
            return
        user_login = prefix.lstrip(":").split("!", 1)[0]
        user_display = tags.get("display-name", user_login)
        user_id = tags.get("user-id", "")
        user_color = tags.get("color", "")
        msg_id = tags.get("id", "")
        is_action = text.startswith("\x01ACTION ") and text.endswith("\x01")
        if is_action:
            text = text[8:-1]
        tmi_ts = tags.get("tmi-sent-ts", "")
        try:
            ts = datetime.fromtimestamp(int(tmi_ts) / 1000.0, tz=timezone.utc).replace(tzinfo=None)
        except (ValueError, OSError):
            ts = datetime.utcnow()

        is_command = text.startswith("!") and len(text) > 1 and not text.startswith("!!")
        emote_list = _emote_names_from_ranges(text, tags.get("emotes", ""))
        badges = _parse_badges(tags.get("badges", ""))
        badge_count = len(badges)
        is_subscriber = any(b["name"] == "subscriber" for b in badges)
        is_moderator = any(b["name"] == "moderator" for b in badges)
        user_type = tags.get("user-type", "")

        async with AsyncSessionLocal() as db:
            streamer = await db.get(Streamer, await self._streamer_db_id(db, login))
            if not streamer:
                return
            session_id = await self._current_session_id(db, streamer.id)

            # Save message
            msg = ChatMessage(
                streamer_id=streamer.id,
                session_id=session_id,
                twitch_msg_id=msg_id,
                user_id=user_id,
                user_login=user_login,
                user_display=user_display,
                user_color=user_color,
                text=text,
                is_action=is_action,
                is_command=is_command,
                timestamp=ts,
                raw_tags=json.dumps(tags, ensure_ascii=False),
            )
            db.add(msg)
            await db.flush()

            # Save emotes
            for em in emote_list:
                db.add(EmoteUsage(
                    message_id=msg.id,
                    emote_id=em["id"],
                    emote_name=em["name"],
                    count=em["count"],
                ))

            # Save command
            if is_command:
                parts = text.split(" ", 1)
                cmd_name = parts[0].lower()
                cmd_args = parts[1] if len(parts) > 1 else ""
                db.add(Command(
                    streamer_id=streamer.id,
                    name=cmd_name,
                    args=cmd_args,
                    user_login=user_login,
                    timestamp=ts,
                ))

            # Track user (ChatUser) — for EVERY message, not just commands
            from sqlalchemy import select, func
            if user_id:
                res = await db.execute(
                    select(ChatUser).where(ChatUser.twitch_user_id == user_id)
                )
                chat_user = res.scalars().first()
                if chat_user:
                    chat_user.login = user_login
                    chat_user.display_name = user_display
                    chat_user.user_type = user_type
                    chat_user.has_profile_image = bool(chat_user.profile_image_url)
                    chat_user.total_messages += 1
                    chat_user.last_seen = ts
                    if not chat_user.first_seen:
                        chat_user.first_seen = ts
                    # Update badges
                    if badges:
                        chat_user.badges = json.dumps(badges, ensure_ascii=False)
                else:
                    chat_user = ChatUser(
                        twitch_user_id=user_id,
                        login=user_login,
                        display_name=user_display,
                        user_type=user_type,
                        total_messages=1,
                        first_seen=ts,
                        last_seen=ts,
                        badges=json.dumps(badges, ensure_ascii=False) if badges else "",
                    )
                    db.add(chat_user)

                # First time seeing this user -> fetch account metadata
                # (creation date / avatar) for the bot detector.
                # Backpressure: never queue more than a small batch, otherwise
                # the shared rate limiter gets flooded on busy chats.
                if (
                    user_id not in self._enriched_users
                    and not chat_user.account_created_at
                    and self._enrich_pending < 40
                ):
                    self._enriched_users.add(user_id)
                    self._enrich_pending += 1

                    async def _run() -> None:
                        try:
                            await self._enrich_user_info(user_login, user_id)
                        finally:
                            self._enrich_pending -= 1

                    asyncio.create_task(_run())

            # Track per-streamer activity (UserActivity) — for every message
            if user_id:
                res = await db.execute(
                    select(UserActivity).where(
                        UserActivity.user_id == user_id,
                        UserActivity.streamer_id == streamer.id,
                    )
                )
                activity = res.scalars().first()
                if activity:
                    activity.message_count += 1
                    activity.last_seen = ts
                    if not activity.first_seen:
                        activity.first_seen = ts
                    activity.user_color = user_color
                    activity.has_color = bool(user_color)
                    activity.badge_count = badge_count
                    activity.is_subscriber = is_subscriber
                    activity.is_moderator = is_moderator
                    # Update last messages (keep last 10)
                    try:
                        msgs = json.loads(activity.last_messages) if activity.last_messages else []
                    except (json.JSONDecodeError, TypeError):
                        msgs = []
                    msgs.append(text[:200])
                    if len(msgs) > 10:
                        msgs = msgs[-10:]
                    activity.last_messages = json.dumps(msgs, ensure_ascii=False)
                else:
                    activity = UserActivity(
                        user_id=user_id,
                        streamer_id=streamer.id,
                        login=user_login,
                        display_name=user_display,
                        message_count=1,
                        first_seen=ts,
                        last_seen=ts,
                        user_color=user_color,
                        has_color=bool(user_color),
                        badge_count=badge_count,
                        is_subscriber=is_subscriber,
                        is_moderator=is_moderator,
                        last_messages=json.dumps([text[:200]], ensure_ascii=False),
                    )
                    db.add(activity)

                # Update total channels for chat user
                res = await db.execute(
                    select(func.count(func.distinct(UserActivity.streamer_id)))
                    .where(UserActivity.user_id == user_id)
                )
                chat_user.total_channels = max(res.scalar() or 0, 1)

            await db.commit()

            # Push the message to connected frontend clients (live feed)
            await hub.broadcast(
                "chat_message",
                {
                    "streamer_id": streamer.id,
                    "streamer_login": login,
                    "session_id": session_id,
                    "id": msg.id,
                    "user_id": user_id,
                    "user_login": user_login,
                    "user_display": user_display,
                    "user_color": user_color,
                    "text": text,
                    "is_command": is_command,
                    "is_action": is_action,
                    "timestamp": ts.isoformat(),
                },
            )

            # Periodic bot detection
            self._msg_counter[login] = self._msg_counter.get(login, 0) + 1
            if self._msg_counter[login] >= self._bot_scan_interval:
                self._msg_counter[login] = 0
                if user_id:
                    asyncio.create_task(self._run_bot_detection(user_id, streamer.id))

    async def _enrich_user_info(self, user_login: str, user_id: str) -> None:
        """Fetch account metadata from Twitch GraphQL and store it on ChatUser."""
        try:
            async with _ENRICH_SEMAPHORE:
                info = await twitch.get_user_info(user_login)
            if not info or info.get("twitch_id") != user_id:
                return
            created = info.get("account_created_at")
            async with AsyncSessionLocal() as db:
                from sqlalchemy import select

                res = await db.execute(
                    select(ChatUser).where(ChatUser.twitch_user_id == user_id)
                )
                chat_user = res.scalars().first()
                if not chat_user:
                    return
                chat_user.profile_image_url = info.get("profile_image_url", "") or ""
                chat_user.bio = info.get("bio", "") or ""
                chat_user.has_profile_image = bool(chat_user.profile_image_url)
                if created and not chat_user.account_created_at:
                    chat_user.account_created_at = parse_ts(created)
                await db.commit()
        except Exception as exc:
            log.debug("User enrichment failed for %s: %s", user_login, exc)

    async def _run_bot_detection(self, user_id: str, streamer_id: int) -> None:
        """Run bot detection for a user in background."""
        try:
            from app.bot_detector import bot_detector
            async with AsyncSessionLocal() as db:
                await bot_detector.update_user_score(db, user_id, streamer_id)
        except Exception as exc:
            log.error("Bot detection error for user %s: %s", user_id, exc)

    async def _handle_clearchat(self, raw: str, tags: dict[str, str], login: str) -> None:
        try:
            _, rest = raw.split(" CLEARCHAT ", 1)
            target_login = ""
            if " :" in rest:
                _, target_login = rest.split(" :", 1)
        except ValueError:
            target_login = ""
        target_user_id = tags.get("target-user-id", "")
        duration = tags.get("ban-duration", "")
        if not target_login and not target_user_id:
            event_type = "clear"  # moderator wiped the whole chat
        else:
            event_type = "timeout" if duration else "ban"
        reason = tags.get("ban-reason", "")
        ts = datetime.utcnow()
        async with AsyncSessionLocal() as db:
            sid = await self._streamer_db_id(db, login)
            if not sid:
                return
            session_id = await self._current_session_id(db, sid)
            event = ChatEvent(
                streamer_id=sid,
                session_id=session_id,
                event_type=event_type,
                target_login=target_login,
                amount=int(duration) if duration else 0,
                reason=reason,
                timestamp=ts,
            )
            db.add(event)
            await db.commit()
            await hub.broadcast(
                "chat_event",
                {
                    "streamer_id": sid,
                    "streamer_login": login,
                    "session_id": session_id,
                    "id": event.id,
                    "event_type": event_type,
                    "target_login": target_login,
                    "user_login": "",
                    "amount": event.amount,
                    "reason": reason,
                    "message": "",
                    "timestamp": ts.isoformat(),
                },
            )

    async def _handle_usernotice(self, raw: str, tags: dict[str, str], login: str) -> None:
        msg_type = tags.get("msg-id", "")
        user_login = tags.get("login", "")
        user_display = tags.get("display-name", user_login)
        system_msg = tags.get("system-msg", "").replace("\\s", " ")
        ts = datetime.utcnow()
        type_map = {
            "sub": "sub", "resub": "resub", "subgift": "subgift",
            "anonsubgift": "subgift", "raid": "raid", "unraid": "unraid",
            "ritual": "ritual", "bitsbadgetier": "bits", "announcement": "announcement",
        }
        event_type = type_map.get(msg_type, msg_type or "usernotice")
        amount = 0
        if msg_type == "raid":
            amount = int(tags.get("msg-param-viewerCount", 0) or 0)
        elif msg_type in ("sub", "resub"):
            amount = int(tags.get("msg-param-cumulativeMonths", 0) or 0)
        elif msg_type == "subgift":
            amount = int(tags.get("msg-param-months", 1) or 1)
        async with AsyncSessionLocal() as db:
            sid = await self._streamer_db_id(db, login)
            if not sid:
                return
            session_id = await self._current_session_id(db, sid)
            event = ChatEvent(
                streamer_id=sid,
                session_id=session_id,
                event_type=event_type,
                user_login=user_login,
                message=system_msg,
                amount=amount,
                timestamp=ts,
            )
            db.add(event)
            await db.commit()
            await hub.broadcast(
                "chat_event",
                {
                    "streamer_id": sid,
                    "streamer_login": login,
                    "session_id": session_id,
                    "id": event.id,
                    "event_type": event_type,
                    "target_login": "",
                    "user_login": user_login,
                    "user_display": user_display,
                    "amount": amount,
                    "reason": "",
                    "message": system_msg or f"{user_display}: {event_type}",
                    "timestamp": ts.isoformat(),
                },
            )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    async def _streamer_db_id(self, db, login: str) -> int | None:
        from sqlalchemy import select
        res = await db.execute(select(Streamer.id).where(Streamer.login == login.lower()))
        row = res.first()
        return row[0] if row else None

    async def _current_session_id(self, db, streamer_id: int) -> int | None:
        from sqlalchemy import select
        res = await db.execute(
            select(StreamSession.id)
            .where(StreamSession.streamer_id == streamer_id, StreamSession.ended_at.is_(None))
            .order_by(StreamSession.started_at.desc())
            .limit(1)
        )
        row = res.first()
        return row[0] if row else None

    async def stop(self) -> None:
        self._running = False
        for task in list(self._tasks.values()):
            task.cancel()
        await asyncio.gather(*self._tasks.values(), return_exceptions=True)
        self._tasks.clear()


# Singleton
chat_parser = ChatParser()