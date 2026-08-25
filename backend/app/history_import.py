"""Shared zonian history importer — used by the API endpoint and the
background backfill daemon so dedupe rules live in exactly one place."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select, func, text as sql_text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ChatMessage, StreamSession


async def import_recent_messages(
    db: AsyncSession,
    streamer_id: int,
    login: str,
    msgs: list[dict],
) -> tuple[int, int]:
    """Insert external messages that are not in the archive yet.

    Returns (imported, skipped_duplicates). Also bumps aggregate user
    counters so audience analytics see the imported history.
    """
    session_id_res = await db.execute(
        select(StreamSession.id)
        .where(StreamSession.streamer_id == streamer_id, StreamSession.ended_at.is_(None))
        .order_by(StreamSession.started_at.desc())
        .limit(1)
    )
    row = session_id_res.first()
    session_id = row[0] if row else None

    res = await db.execute(
        select(ChatMessage.twitch_msg_id).where(
            ChatMessage.streamer_id == streamer_id, ChatMessage.twitch_msg_id != ""
        )
    )
    existing_ids = {r[0] for r in res.all()}

    imported = skipped = 0
    user_msg_delta: dict[str, int] = {}
    for m in msgs:
        key = m["msg_id"]
        if key and key in existing_ids:
            skipped += 1
            continue
        if not key:
            dup = await db.execute(
                select(ChatMessage.id).where(
                    ChatMessage.streamer_id == streamer_id,
                    ChatMessage.user_login == m["user_login"],
                    ChatMessage.text == m["text"],
                    ChatMessage.timestamp == m["timestamp"],
                ).limit(1)
            )
            if dup.first():
                skipped += 1
                continue
        db.add(ChatMessage(
            streamer_id=streamer_id,
            session_id=session_id,
            twitch_msg_id=key,
            user_id=m["user_id"],
            user_login=m["user_login"],
            user_display=m["user_display"],
            user_color=m["user_color"],
            text=m["text"],
            is_action=m["is_action"],
            is_command=m["is_command"],
            timestamp=m["timestamp"],
        ))
        imported += 1
        if key:
            existing_ids.add(key)
        if m["user_id"]:
            user_msg_delta[m["user_id"]] = user_msg_delta.get(m["user_id"], 0) + 1

    await db.commit()

    for uid, n in user_msg_delta.items():
        try:
            await db.execute(sql_text(
                "UPDATE user_activities SET message_count = message_count + :n "
                "WHERE user_id = :uid AND streamer_id = :sid"
            ), {"n": n, "uid": uid, "sid": streamer_id})
            await db.execute(sql_text(
                "UPDATE chat_users SET total_messages = total_messages + :n "
                "WHERE twitch_user_id = :uid"
            ), {"n": n, "uid": uid})
        except Exception:
            pass
    await db.commit()
    return imported, skipped
