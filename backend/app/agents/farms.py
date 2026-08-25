"""A4 «Кластеризатор ферм» — bot-farm case builder.

Methodology (v2, anti-transitive-explosion):
  Weak signals alone never merge accounts. An EDGE requires either
    - >= 2 independent weak signals on the same pair
        (name_template | same_creation_date | cadence), or
    - the strong `cadence-multi-channel signal by itself.
  This keeps organic naming habits / popular birthdays from gluing
  half of Twitch into one fake mega-farm.

Output case files: members, evidence signals, real channels served,
aggregated bot scores, avatar absence share.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models import ChatUser, Streamer, UserActivity

DIGITS = re.compile(r"\d+")

# Known moderation/service bots: they sit in thousands of channels by design.
SERVICE_BOTS = {
    "fossabot", "nightbot", "streamelements", "moobot", "soundalerts",
    "commanderroot", "kofistreambot", "wizebot", "streamlabs", "creatisbot",
    "botrixoficial", "sery_bot", "velflix_fresh_bot", "anotherttvviewer",
    "viewerpromotionsbot", "promotionalemissionsbot", "livethreadbot",
    "hexanomebot", "botappfactory", "botrixoficial2", "guardabot",
}


def name_template(login: str) -> tuple[str, int] | None:
    letters = DIGITS.sub("", login.lower())
    digits_len = len(login) - len(letters)
    if digits_len < 3 or len(letters) < 4:
        return None
    return (letters, digits_len)


class UnionFind:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


async def scan(days: float = 30, min_size: int = 4) -> dict:
    since = datetime.utcnow() - timedelta(days=days)
    async with AsyncSessionLocal() as db:
        users = (
            await db.execute(select(ChatUser))
        ).scalars().all()

    info: dict[str, ChatUser] = {}
    for u in users:
        info[u.login.lower()] = u

    candidates = [
        lg for lg, u in info.items()
        if lg not in SERVICE_BOTS
    ]

    uf = UnionFind()
    pair_signals: dict[tuple[str, str], set[str]] = defaultdict(set)

    def add_group(members: list[str], signal: str, hard: bool = False):
        ms = sorted(set(members))
        if len(ms) < 3:
            return
        for i in range(len(ms)):
            for j in range(i + 1, len(ms)):
                key = (ms[i], ms[j])
                sig = pair_signals[key]
                if len(sig) < 6:
                    sig.add(signal)
                if hard or len(sig) >= 2:
                    uf.union(ms[i], ms[j])

    # ---- R1: name templates (weak) ------------------------------------
    tpl_groups: dict[tuple, list[str]] = defaultdict(list)
    for lg in candidates:
        t = name_template(lg)
        if t:
            tpl_groups[t].append(lg)
    for members in tpl_groups.values():
        if 4 <= len(members) <= 40:
            add_group(members, "name_template")

    # ---- R2: creation-date batches (weak) ------------------------------
    born_groups: dict[str, list[str]] = defaultdict(list)
    for lg in candidates:
        u = info[lg]
        if u.account_created_at:
            born_groups[u.account_created_at.date().isoformat()].append(lg)
    for members in born_groups.values():
        if 4 <= len(members) <= 120:
            add_group(members, "same_creation_date")

    # ---- R3: cadence fingerprints (STRONG) -----------------------------
    from app.agents import cadence as cadence_mod
    cad = await cadence_mod.scan(days=days)
    for cluster in cad.get("cadence_clusters", []):
        if cluster["multi_channel_members"] >= 2:
            add_group([m["login"].lower() for m in cluster["members"]],
                      "cadence_multi_channel", hard=True)

    comps: dict[str, list[str]] = defaultdict(list)
    for node in list(uf.parent):
        comps[uf.find(node)].append(node)

    cases = []
    for root, members in comps.items():
        if len(members) < min_size:
            continue
        signals = sorted(set().union(*(pair_signals.get(
            (min(a, b), max(a, b)), set())
            for a in members[:60] for b in members[:60] if a < b)) or {"merged"})

        sample = members[:200]
        served: set[str] = set()
        for i in range(0, len(sample), 400):
            chunk = sample[i:i + 400]
            rows = await db.execute(
                select(UserActivity.streamer_id, Streamer.login)
                .join(Streamer, Streamer.id == UserActivity.streamer_id)
                .where(UserActivity.login.in_(chunk))
            )
            for _sid, slog in rows.all():
                served.add(slog)

        scores, no_avatar, dates = [], 0, []
        for lg in members:
            u = info.get(lg)
            if not u:
                continue
            scores.append(u.bot_score or 0)
            if not (u.profile_image_url or ""):
                no_avatar += 1
            if u.account_created_at:
                dates.append(u.account_created_at.date().isoformat())

        cases.append({
            "case_id": f"FARM-{abs(hash(root)) % 100000}",
            "size": len(members),
            "signals": signals,
            "channels_served": sorted(served),
            "channels_count": len(served),
            "avg_bot_score": round(sum(scores) / len(scores)) if scores else 0,
            "no_avatar_share": round(no_avatar / max(len(members), 1), 2),
            "creation_dates": [min(dates), max(dates)] if dates else None,
            "members_sample": sorted(members)[:30],
        })

    cases.sort(key=lambda c: (-len(c["signals"]), -c["size"]))
    return {
        "days": days,
        "accounts_analyzed": len(candidates),
        "farms": cases[:40],
    }
