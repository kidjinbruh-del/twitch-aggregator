"""A3 «Каденс-аналитик» — typing rhythm fingerprints.

Humans differ; bot templates share one cadence. We bucket each user by
(mean message length, length variability, typical inter-message gap) and
report groups of 3+ accounts sharing an identical signature — especially
across different channels.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models import ChatMessage


def signature(lengths: list[int], intervals: list[float]) -> tuple | None:
    if len(lengths) < 5:
        return None
    mean_len = sum(lengths) / len(lengths)
    var = sum((x - mean_len) ** 2 for x in lengths) / len(lengths)
    std_len = var ** 0.5
    mean_gap = (sum(intervals) / len(intervals)) if intervals else -1.0
    return (
        round(mean_len / 4),          # length class (±4 chars)
        round(std_len / 3),           # variability class
        round(min(mean_gap, 60) / 5), # gap class (±5 s, capped at 60 s)
    )


async def scan(days: float = 7) -> dict:
    since = datetime.utcnow() - timedelta(days=days)
    async with AsyncSessionLocal() as db:
        rows = (
            await db.execute(
                select(ChatMessage.user_id, ChatMessage.user_login,
                       ChatMessage.streamer_id, ChatMessage.timestamp, ChatMessage.text)
                .where(ChatMessage.timestamp >= since, ChatMessage.user_id != "")
                .order_by(ChatMessage.user_id, ChatMessage.timestamp)
            )
        ).all()

    users: dict[str, dict] = {}
    prev_ts: dict[str, datetime] = {}
    for uid, login, sid, ts, text in rows:
        e = users.setdefault(uid, {"login": login, "lengths": [], "gaps": [], "channels": set()})
        text = text or ""
        if not text.startswith("!"):            # commands are templated by nature
            e["lengths"].append(len(text))
        last = prev_ts.get(uid)
        if last is not None:
            gap = (ts - last).total_seconds()
            if 2 <= gap <= 900:                 # meaningful conversational gaps only
                e["gaps"].append(gap)
        prev_ts[uid] = ts
        e["channels"].add(sid)

    groups: dict[tuple, list[dict]] = {}
    for uid, e in users.items():
        sig = signature(e["lengths"], e["gaps"])
        if sig is None:
            continue
        groups.setdefault(sig, []).append({
            "user_id": uid,
            "login": e["login"],
            "channels": len(e["channels"]),
            "messages": len(e["lengths"]) + len([1 for _ in e["gaps"]]),
        })

    clusters = []
    for sig, members in groups.items():
        if len(members) < 3:
            continue
        multi_channel = sum(1 for m in members if m["channels"] > 1)
        if multi_channel < 2:                   # same-channel friends are organic
            continue
        clusters.append({
            "signature": {"len_class": sig[0], "variability": sig[1], "gap_class": sig[2]},
            "size": len(members),
            "multi_channel_members": multi_channel,
            "members": sorted(members, key=lambda m: -m["messages"])[:25],
        })

    clusters.sort(key=lambda c: (-c["multi_channel_members"], -c["size"]))
    return {"days": days, "users_profiled": len(users), "cadence_clusters": clusters[:30]}
