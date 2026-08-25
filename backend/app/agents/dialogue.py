"""B2 «Диалогограф» — conversation graph health.

Real chats talk TO each other. Bot-filled chats broadcast into the void.
We build a mention graph (@login), measure how many chatters participate in
at least one exchange, and check question/answer markers.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models import ChatMessage

MENTION = re.compile(r"@([a-zA-Z0-9_]{3,})")
QUESTION = ("?",)


async def scan(streamer_id: int, hours: float = 6) -> dict:
    since = datetime.utcnow() - timedelta(hours=hours)
    async with AsyncSessionLocal() as db:
        rows = (
            await db.execute(
                select(ChatMessage.user_login, ChatMessage.text)
                .where(ChatMessage.streamer_id == streamer_id,
                       ChatMessage.timestamp >= since)
            )
        ).all()

    if not rows:
        return {"streamer_id": streamer_id, "hours": hours,
                "note": "нет сообщений за окно"}

    logins = {lg.lower() for lg, _ in rows}
    edges: dict[tuple[str, str], int] = defaultdict(int)
    chatters: set[str] = set()
    questions = 0
    for lg, text in rows:
        lg_l = (lg or "").lower()
        chatters.add(lg_l)
        text = text or ""
        if any(q in text for q in QUESTION):
            questions += 1
        for m in MENTION.findall(text):
            target = m.lower()
            if target in logins and target != lg_l:
                edges[(lg_l, target)] += 1

    linked_users = {a for a, _ in edges} | {b for _, b in edges}
    mutual = sum(1 for (a, b) in edges if (b, a) in edges)

    density = len(linked_users) / len(chatters) if chatters else 0
    q_rate = questions / len(rows) if rows else 0

    flags = []
    if density < 0.05:
        flags.append(f"диалоговая плотность {density:.1%} — чат «в пустоту»")
    if q_rate < 0.01:
        flags.append(f"вопросы составляют {q_rate:.2%} сообщений — нулевая вовлечённость")

    return {
        "streamer_id": streamer_id,
        "hours": hours,
        "chatters": len(chatters),
        "mention_edges": len(edges),
        "mutual_exchanges": mutual,
        "dialog_density": round(density, 4),
        "question_rate": round(q_rate, 4),
        "flags": flags,
    }
