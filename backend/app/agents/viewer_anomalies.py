"""Nameless view-bot forensics on the viewer timeseries (Category 1).

Moved here so both the API endpoint and the investigator agent share one
implementation:
  - plateau : viewers frozen within ±2% for 45+ minutes
  - step    : sudden jump without chat backing (<0.02 msgs per new viewer)
  - dead_chat: chatters/viewers < 0.4% for 30+ consecutive minutes
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ChatMessage, OnlineSnapshot


async def viewer_flags(db: AsyncSession, streamer_id: int, hours: int = 24) -> dict:
    since = datetime.utcnow() - timedelta(hours=hours)
    rows = (
        await db.execute(
            select(OnlineSnapshot.timestamp, OnlineSnapshot.viewers)
            .where(OnlineSnapshot.streamer_id == streamer_id,
                   OnlineSnapshot.timestamp >= since)
            .order_by(OnlineSnapshot.timestamp)
        )
    ).all()
    pts = [(t, v) for t, v in rows if v and v > 0]
    if len(pts) < 10:
        return {"hours": hours, "flags": [], "note": "недостаточно данных"}

    msg_rows = (
        await db.execute(
            select(ChatMessage.timestamp, ChatMessage.id)
            .where(ChatMessage.streamer_id == streamer_id, ChatMessage.timestamp >= since)
        )
    ).all()
    minute_msgs: dict[str, int] = {}
    for ts, _id in msg_rows:
        key = ts.strftime("%Y-%m-%d %H:%M")
        minute_msgs[key] = minute_msgs.get(key, 0) + 1

    def msgs_between(t1: datetime, t2: datetime) -> int:
        c = 0
        cur = t1.replace(second=0, microsecond=0)
        while cur <= t2:
            c += minute_msgs.get(cur.strftime("%Y-%m-%d %H:%M"), 0)
            cur += timedelta(minutes=1)
        return c

    flags: list[dict] = []

    # --- plateaus ---
    i, n = 0, len(pts)
    while i < n:
        base = pts[i][1]
        j = i
        while j < n and abs(pts[j][1] - base) / max(base, 1) <= 0.02:
            j += 1
        span = (pts[j - 1][0] - pts[i][0]).total_seconds()
        if span >= 45 * 60 and base >= 30:
            flags.append({
                "type": "plateau",
                "severity": "high" if span >= 90 * 60 else "medium",
                "start": pts[i][0].isoformat(), "end": pts[j - 1][0].isoformat(),
                "minutes": round(span / 60), "viewers": base,
                "detail": f"Онлайн заморожен на ~{base} зрителей {round(span/60)} мин "
                          f"(колебания ≤2%) — живая аудитория так не ведёт себя",
            })
        i = max(j, i + 1)

    # --- steps without chat backing ---
    for k in range(1, n):
        dt = (pts[k][0] - pts[k - 1][0]).total_seconds()
        if dt <= 0 or dt > 8 * 60:
            continue
        prev_v, new_v = pts[k - 1][1], pts[k][1]
        growth = new_v - prev_v
        if prev_v >= 100 and growth >= max(75, prev_v * 0.15):
            mc = msgs_between(pts[k - 1][0], pts[k][0])
            mpn = mc / growth if growth else None
            if mc == 0 or (mpn is not None and mpn < 0.02):
                flags.append({
                    "type": "step",
                    "severity": "high" if (mpn or 0) < 0.005 else "medium",
                    "start": pts[k - 1][0].isoformat(), "end": pts[k][0].isoformat(),
                    "viewers_before": prev_v, "viewers_after": new_v,
                    "messages_in_window": mc,
                    "detail": f"+{growth} зрителей за {round(dt/60)} мин при {mc} сообщениях "
                              f"({(mpn or 0):.3f} сообщ./зрителя) — приток «немых»",
                })

    # --- dead chat stretches ---
    buckets = []
    cur_start = pts[0][0].replace(minute=(pts[0][0].minute // 10) * 10, second=0, microsecond=0)
    cur = {"start": cur_start, "vsum": 0, "vcnt": 0}
    for t, v in pts:
        b = t.replace(minute=(t.minute // 10) * 10, second=0, microsecond=0)
        if b != cur["start"]:
            buckets.append(cur)
            cur = {"start": b, "vsum": 0, "vcnt": 0}
        cur["vsum"] += v
        cur["vcnt"] += 1
    buckets.append(cur)

    run, run_start = 0, None
    for b in buckets:
        avg_v = b["vsum"] / max(b["vcnt"], 1)
        # proxy: messages per minute per 100 viewers
        m = sum(
            minute_msgs.get(
                (b["start"] + timedelta(minutes=i)).strftime("%Y-%m-%d %H:%M"), 0
            )
            for i in range(10)
        ) / 10.0
        per_100 = m / max(avg_v / 100, 1)
        dead = avg_v >= 150 and per_100 < 0.4
        if dead:
            run += 1
            if run == 1:
                run_start = b["start"]
        else:
            if run >= 3:
                flags.append({
                    "type": "dead_chat", "severity": "medium",
                    "start": run_start.isoformat(), "end": b["start"].isoformat(),
                    "minutes": run * 10,
                    "detail": f"{run*10} мин подряд: активность чата <0.4 сообщений "
                              f"на 100 зрителей в минуту",
                })
            run = 0
    if run >= 3:
        flags.append({
            "type": "dead_chat", "severity": "medium",
            "start": run_start.isoformat(), "end": buckets[-1]["start"].isoformat(),
            "minutes": run * 10,
            "detail": f"{run*10} мин подряд: активность чата <0.4 сообщений на 100 зрителей в минуту",
        })

    rank = {"high": 0, "medium": 1, "low": 2}
    flags.sort(key=lambda f: rank.get(f["severity"], 3))
    return {"hours": hours, "flags_count": len(flags), "flags": flags}
