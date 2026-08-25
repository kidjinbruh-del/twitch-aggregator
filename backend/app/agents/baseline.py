"""A1 «Базлайн» — control-group statistics.

Every detector compares behaviour against peers of the same size bucket
instead of absolute thresholds. Buckets by average live viewers:
  small (<100), mid (100–1000), large (>=1000).
"""
from __future__ import annotations

import statistics
from datetime import datetime, timedelta

from sqlalchemy import select, func

from app.database import AsyncSessionLocal
from app.models import ChatMessage, Streamer, OnlineSnapshot


def _median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


async def compute(days: float = 7) -> dict:
    """Per-size-bucket baseline of organic behaviour."""
    since = datetime.utcnow() - timedelta(days=days)
    async with AsyncSessionLocal() as db:
        streamers = (await db.execute(select(Streamer))).scalars().all()
        buckets: dict[str, list[dict]] = {"small": [], "mid": [], "large": []}

        for s in streamers:
            avg_v = (
                await db.execute(
                    select(func.avg(OnlineSnapshot.viewers)).where(
                        OnlineSnapshot.streamer_id == s.id, OnlineSnapshot.timestamp >= since
                    )
                )
            ).scalar()
            if not avg_v or avg_v < 1:
                continue
            chatters = (
                await db.execute(
                    select(func.count(func.distinct(ChatMessage.user_id))).where(
                        ChatMessage.streamer_id == s.id,
                        ChatMessage.timestamp >= since,
                        ChatMessage.user_id != "",
                    )
                )
            ).scalar() or 0
            msgs = (
                await db.execute(
                    select(func.count(ChatMessage.id)).where(
                        ChatMessage.streamer_id == s.id, ChatMessage.timestamp >= since
                    )
                )
            ).scalar() or 0
            bucket = "small" if avg_v < 100 else "mid" if avg_v < 1000 else "large"
            buckets[bucket].append({
                "streamer_id": s.id,
                "avg_viewers": round(avg_v),
                "chatter_ratio": chatters / avg_v if avg_v else 0,
                "msg_per_chatter": msgs / chatters if chatters else 0,
            })

    out = {}
    for name, rows in buckets.items():
        out[name] = {
            "channels": len(rows),
            "chatter_ratio_median": _median([r["chatter_ratio"] for r in rows]),
            "msg_per_chatter_median": _median([r["msg_per_chatter"] for r in rows]),
        }
    return {"days": days, "buckets": out}


def bucket_for(avg_viewers: float) -> str:
    return "small" if avg_viewers < 100 else "mid" if avg_viewers < 1000 else "large"
