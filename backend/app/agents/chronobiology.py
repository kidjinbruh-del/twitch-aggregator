"""A2 «Хронобиолог» — per-user activity clocks.

Flags accounts that behave like they never sleep: active in too many
distinct hours of the day and/or disproportionately active at deep night
(03:00–06:00 local server time, RU audience assumption).
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models import ChatMessage


NIGHT_HOURS = {1, 2, 3, 4, 5, 6}
MIN_MSGS = 30


async def scan(days: float = 7) -> dict:
    since = datetime.utcnow() - timedelta(days=days)
    async with AsyncSessionLocal() as db:
        rows = (
            await db.execute(
                select(ChatMessage.user_id, ChatMessage.user_login, ChatMessage.timestamp)
                .where(ChatMessage.timestamp >= since, ChatMessage.user_id != "")
            )
        ).all()

    per_user: dict[str, dict] = {}
    for uid, login, ts in rows:
        entry = per_user.setdefault(uid, {"login": login, "hours": set(), "night": 0, "total": 0})
        local = ts  # timestamps stored naive-UTC; treat as server-local (RU)
        entry["hours"].add(local.hour)
        if local.hour in NIGHT_HOURS:
            entry["night"] += 1
        entry["total"] += 1

    suspects = []
    for uid, e in per_user.items():
        if e["total"] < MIN_MSGS:
            continue
        span = len(e["hours"])
        night_share = e["night"] / e["total"]
        reasons = []
        if span >= 20:
            reasons.append(f"активен в {span}/24 часов суток")
        if night_share >= 0.25:
            reasons.append(f"{night_share:.0%} сообщений глубокой ночью")
        if reasons:
            suspects.append({
                "user_id": uid,
                "login": e["login"],
                "active_hours": span,
                "messages": e["total"],
                "night_share": round(night_share, 3),
                "reasons": reasons,
            })

    suspects.sort(key=lambda s: (-s["messages"], -s["active_hours"]))
    return {"days": days, "scanned_users": len(per_user), "suspects": suspects[:50]}
