"""B1 «Лексиколог» — template phrases & lexical diversity.

- Shingle fingerprints: word 3-grams per user; pairwise Jaccard inside a
  group finds accounts posting from the same phrase template.
- Lexical diversity: type-token ratio flags accounts that repeat themselves
  like a broken record.
Pure python, bounded caps so it never blows up on busy chats.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models import ChatMessage


_TOKEN = re.compile(r"[a-zA-Zа-яА-ЯёЁ0-9]+")
EMOTE_ONLY = re.compile(r"^[\W_]+$")


def normalize(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN.findall(text) if len(t) > 1]


def shingles(words: list[str], n: int = 3) -> set[str]:
    if len(words) < n:
        return set()
    return {" ".join(words[i:i + n]) for i in range(len(words) - n + 1)}


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    return inter / (len(a) + len(b) - inter)


async def scan(streamer_id: int | None = None, days: float = 7,
               top_users: int = 40, msgs_per_user: int = 120) -> dict:
    since = datetime.utcnow() - timedelta(days=days)
    async with AsyncSessionLocal() as db:
        stmt = (
            select(ChatMessage.user_id, ChatMessage.user_login, ChatMessage.streamer_id,
                   ChatMessage.text)
            .where(ChatMessage.timestamp >= since,
                   ChatMessage.user_id != "",
                   ChatMessage.is_command.is_(False))
        )
        if streamer_id:
            stmt = stmt.where(ChatMessage.streamer_id == streamer_id)

        per_user_msgs: dict[str, list] = defaultdict(list)
        user_meta: dict[str, str] = {}
        for uid, login, sid, text in (await db.execute(stmt)).all():
            bucket = per_user_msgs[uid]
            if len(bucket) >= msgs_per_user:
                continue
            bucket.append((sid, text or ""))
            user_meta[uid] = login

        # keep the most talkative users only — pairwise comparison is O(n²)
        top = sorted(per_user_msgs, key=lambda u: -len(per_user_msgs[u]))[:top_users]

        shingle_sets: dict[str, set[str]] = {}
        diversity: dict[str, dict] = {}
        for uid in top:
            words: list[str] = []
            for _sid, text in per_user_msgs[uid]:
                if EMOTE_ONLY.match(text.strip()):
                    continue
                words.extend(normalize(text))
            shingle_sets[uid] = shingles(words)
            cnt = Counter(words)
            total = sum(cnt.values())
            diversity[uid] = {
                "login": user_meta[uid],
                "tokens": total,
                "ttr": round(len(cnt) / total, 3) if total else None,
                "channels": {sid for sid, _ in per_user_msgs[uid]},
            }

        # pairwise template detection
        uids = list(top)
        pairs = []
        for i in range(len(uids)):
            for j in range(i + 1, len(uids)):
                a, b = uids[i], uids[j]
                sim = jaccard(shingle_sets[a], shingle_sets[b])
                if sim >= 0.35:
                    shared_channels = len(
                        {s for s, _ in per_user_msgs[a]} & {s for s, _ in per_user_msgs[b]}
                    )
                    pairs.append({
                        "a": {"user_id": a, "login": user_meta[a]},
                        "b": {"user_id": b, "login": user_meta[b]},
                        "similarity": round(sim, 3),
                        "shared_shingles": len(shingle_sets[a] & shingle_sets[b]),
                        "shared_channels": shared_channels,
                    })

        low_diversity = [
            {"user_id": uid, **diversity[uid]}
            for uid in uids
            if diversity[uid]["ttr"] is not None and diversity[uid]["tokens"] >= 60
            and diversity[uid]["ttr"] < 0.15
        ]

        pairs.sort(key=lambda p: -p["similarity"])
        return {
            "days": days,
            "users_analyzed": len(uids),
            "template_pairs": pairs[:30],
            "low_diversity": sorted(low_diversity, key=lambda x: x["ttr"])[:30],
        }
