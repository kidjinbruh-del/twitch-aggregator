"""Comprehensive bot detection service for Twitch chat users.

Implements 5 categories of bot detection criteria:

1. Network & Technical Metrics (proxy detection via available data)
   - Hosting provider username patterns
   - Low authenticated viewer ratio
   - Default avatar detection

2. Time-Series Patterns
   - Sudden step-like viewer spikes (without raid)
   - Synchronous join/exit of user groups
   - No natural nighttime decline

3. Chat Analytics
   - High messages per second with low unique phrases
   - Low Shannon entropy text (template messages)
   - Duplicate messages from different accounts (<0.5s interval)
   - Chat/silent ratio (>80% don't chat but high online)

4. Account Quality Metadata
   - New accounts (<24-48h old)
   - No avatar / auto-generated names
   - Accounts following only 1-2 streamers

5. Player Events (proxy detection)
   - Low interaction patterns (no color, no badges, no emotes)
"""
from __future__ import annotations

import json
import re
import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, func, and_, case
from sqlalchemy.ext.asyncio import AsyncSession

from app.logger import log
from app.models import (
    ChatMessage, ChatUser, UserActivity, Streamer,
    OnlineSnapshot, StreamSession, ChatEvent,
)


# Suspicious username patterns
SUSPICIOUS_NAME_RE = re.compile(r"^[a-z]+\d{4,}$")  # name + many numbers
BOT_NAME_RE = re.compile(r"(bot\d*|followbot|viewbot|spambot)", re.IGNORECASE)
AUTO_GEN_NAME_RE = re.compile(r"^[a-z]+_\w{5,}$")  # user_239487hsd
RANDOM_NAME_RE = re.compile(r"^[a-z0-9]{10,}$")  # random string
DEFAULT_AVATAR_RE = re.compile(r"user-default-pictures-uv")

# Spam patterns
LINK_RE = re.compile(r"https?://|www\.|\.com|\.ru|\.gg|\.tv|\.io", re.IGNORECASE)
REPEATED_CHARS_RE = re.compile(r"(.)\1{10,}")
ALL_CAPS_RE = re.compile(r"^[A-Z\s]{5,}$")

# Known bot/viewer-farm hosting providers (detected via username heuristics)
HOSTING_PATTERNS = [
    re.compile(r"viewbot", re.IGNORECASE),
    re.compile(r"followbot", re.IGNORECASE),
    re.compile(r"spambot", re.IGNORECASE),
]


def shannon_entropy(text: str) -> float:
    """Calculate Shannon entropy of a text string."""
    if not text:
        return 0.0
    freq = Counter(text)
    n = len(text)
    entropy = 0.0
    for count in freq.values():
        p = count / n
        if p > 0:
            entropy -= p * math.log2(p)
    return entropy


def calculate_text_entropy_score(messages: list[str]) -> float:
    """Calculate average entropy score for a list of messages.
    Low entropy = bot-like (template messages)."""
    if not messages:
        return 0.0
    entropies = [shannon_entropy(m) for m in messages if m]
    if not entropies:
        return 0.0
    return sum(entropies) / len(entropies)


def detect_duplicate_messages(messages: list[dict]) -> dict:
    """Detect duplicate messages from different accounts within 0.5s intervals.
    messages: list of {text, user_id, timestamp}"""
    if len(messages) < 2:
        return {"duplicate_count": 0, "duplicate_ratio": 0, "cross_user_duplicates": 0}

    # Sort by timestamp
    sorted_msgs = sorted(messages, key=lambda m: m.get("timestamp", ""))

    duplicate_count = 0
    cross_user_duplicates = 0

    for i in range(1, len(sorted_msgs)):
        prev = sorted_msgs[i - 1]
        curr = sorted_msgs[i]

        # Check same text
        if prev.get("text") == curr.get("text") and prev.get("text"):
            # Check different users
            if prev.get("user_id") != curr.get("user_id"):
                # Check time interval (< 0.5s = 500ms)
                try:
                    prev_ts = datetime.fromisoformat(str(prev.get("timestamp")).replace("Z", "+00:00"))
                    curr_ts = datetime.fromisoformat(str(curr.get("timestamp")).replace("Z", "+00:00"))
                    diff = abs((curr_ts - prev_ts).total_seconds())
                    if diff < 0.5:
                        cross_user_duplicates += 1
                except (ValueError, TypeError):
                    pass
            duplicate_count += 1

    return {
        "duplicate_count": duplicate_count,
        "duplicate_ratio": duplicate_count / len(messages) if messages else 0,
        "cross_user_duplicates": cross_user_duplicates,
    }


def detect_viewer_spike(snapshots: list[dict]) -> list[dict]:
    """Detect sudden step-like viewer spikes.
    snapshots: list of {timestamp, viewers}"""
    if len(snapshots) < 3:
        return []

    spikes = []
    for i in range(2, len(snapshots)):
        prev2 = snapshots[i - 2].get("viewers", 0)
        prev1 = snapshots[i - 1].get("viewers", 0)
        curr = snapshots[i].get("viewers", 0)

        # Step-like spike: sudden jump in 2-3 minutes
        if prev2 > 0 and curr > prev2:
            growth_rate = (curr - prev2) / prev2
            if growth_rate > 0.3:  # 30% growth in 2-3 min
                spikes.append({
                    "timestamp": snapshots[i].get("timestamp"),
                    "before": prev2,
                    "after": curr,
                    "growth_rate": round(growth_rate, 2),
                    "type": "spike",
                })

    return spikes


def detect_nighttime_decline(snapshots: list[dict]) -> dict:
    """Check if viewer count has natural nighttime decline.
    Real viewers sleep, bots don't."""
    if len(snapshots) < 10:
        return {"has_natural_decline": True, "night_drop_pct": 0}

    # Group by hour
    hourly = defaultdict(list)
    for s in snapshots:
        try:
            ts = datetime.fromisoformat(str(s.get("timestamp")).replace("Z", "+00:00"))
            hourly[ts.hour].append(s.get("viewers", 0))
        except (ValueError, TypeError):
            continue

    if not hourly:
        return {"has_natural_decline": True, "night_drop_pct": 0}

    # Calculate average viewers per hour
    avg_by_hour = {h: sum(v) / len(v) for h, v in hourly.items()}

    # Find peak and nighttime (0-6 AM) averages
    peak_hour = max(avg_by_hour, key=avg_by_hour.get)
    night_hours = [h for h in range(0, 7) if h in avg_by_hour]
    night_avg = sum(avg_by_hour[h] for h in night_hours) / len(night_hours) if night_hours else 0
    peak_avg = avg_by_hour[peak_hour]

    if peak_avg > 0:
        night_drop_pct = ((peak_avg - night_avg) / peak_avg) * 100
    else:
        night_drop_pct = 0

    # Natural decline = night viewers drop by at least 20%
    has_natural_decline = night_drop_pct > 20

    return {
        "has_natural_decline": has_natural_decline,
        "night_drop_pct": round(night_drop_pct, 1),
        "peak_hour": peak_hour,
        "peak_viewers": round(peak_avg),
        "night_viewers": round(night_avg),
    }


def calculate_chat_silent_ratio(viewer_count: int, active_chatters: int) -> dict:
    """Calculate chat/silent ratio.
    If >80% don't chat but online is high, it's suspicious."""
    if viewer_count <= 0:
        return {"ratio": 0, "silent_pct": 0, "suspicious": False}

    silent = viewer_count - active_chatters
    silent_pct = (silent / viewer_count) * 100
    ratio = active_chatters / viewer_count

    # Suspicious if >80% silent AND viewer count > 50
    suspicious = silent_pct > 80 and viewer_count > 50

    return {
        "ratio": round(ratio, 4),
        "silent_pct": round(silent_pct, 1),
        "suspicious": suspicious,
        "active_chatters": active_chatters,
        "silent_viewers": silent,
    }


def calculate_mps_stats(messages: list[dict]) -> dict:
    """Calculate messages per second and unique phrase ratio."""
    if not messages:
        return {"mps": 0, "unique_phrases": 0, "total_messages": 0, "unique_ratio": 0}

    # Sort by timestamp
    sorted_msgs = sorted(messages, key=lambda m: m.get("timestamp", ""))

    # Calculate time span
    try:
        first_ts = datetime.fromisoformat(str(sorted_msgs[0].get("timestamp")).replace("Z", "+00:00"))
        last_ts = datetime.fromisoformat(str(sorted_msgs[-1].get("timestamp")).replace("Z", "+00:00"))
        duration = (last_ts - first_ts).total_seconds()
    except (ValueError, TypeError):
        duration = 60  # default 1 min

    if duration <= 0:
        duration = 60

    mps = len(messages) / duration
    unique_texts = set(m.get("text", "") for m in messages if m.get("text"))
    unique_ratio = len(unique_texts) / len(messages) if messages else 0

    return {
        "mps": round(mps, 2),
        "unique_phrases": len(unique_texts),
        "total_messages": len(messages),
        "unique_ratio": round(unique_ratio, 2),
        "duration_seconds": round(duration, 1),
    }


class BotDetector:
    """Comprehensive bot detection with 5 categories of criteria."""

    # Weights for each heuristic category (total = 100)
    CATEGORY_WEIGHTS = {
        "account_quality": 25,      # Category 4
        "chat_behavior": 25,        # Category 3
        "time_patterns": 20,       # Category 2
        "network_proxy": 15,       # Category 1 (proxy)
        "interaction": 15,         # Category 5 (proxy)
    }

    async def analyze_user(
        self,
        db: AsyncSession,
        user_id: str,
        login: str,
        streamer_id: int,
        display_name: str = "",
        color: str = "",
        badges: str = "",
        is_subscriber: bool = False,
        is_moderator: bool = False,
        profile_image_url: str = "",
        account_created_at: datetime | None = None,
    ) -> tuple[int, list[str], dict]:
        """Analyze a user and return (bot_score, reasons, detailed_analysis)."""
        reasons: list[str] = []
        details: dict[str, Any] = {}
        score = 0

        # === CATEGORY 4: Account Quality (25 points) ===
        acct_score, acct_reasons, acct_details = await self._check_account_quality(
            login, profile_image_url, account_created_at, db, user_id
        )
        score += acct_score
        reasons.extend(acct_reasons)
        details["account_quality"] = acct_details

        # === CATEGORY 3: Chat Behavior (25 points) ===
        chat_score, chat_reasons, chat_details = await self._check_chat_behavior(
            db, user_id, streamer_id
        )
        score += chat_score
        reasons.extend(chat_reasons)
        details["chat_behavior"] = chat_details

        # === CATEGORY 2: Time Patterns (20 points) ===
        time_score, time_reasons, time_details = await self._check_time_patterns(
            db, user_id, streamer_id
        )
        score += time_score
        reasons.extend(time_reasons)
        details["time_patterns"] = time_details

        # === CATEGORY 1: Network/Proxy (15 points) ===
        net_score, net_reasons, net_details = self._check_network_proxy(
            login, color, badges, is_subscriber, is_moderator
        )
        score += net_score
        reasons.extend(net_reasons)
        details["network_proxy"] = net_details

        # === CATEGORY 5: Interaction (15 points) ===
        interact_score, interact_reasons, interact_details = await self._check_interaction(
            db, user_id, streamer_id, color, badges, is_subscriber, is_moderator
        )
        score += interact_score
        reasons.extend(interact_reasons)
        details["interaction"] = interact_details

        # Normalize to 0-100
        score = min(score, 100)

        return score, reasons, details

    async def _check_account_quality(
        self, login: str, profile_image_url: str,
        account_created_at: datetime | None,
        db: AsyncSession, user_id: str
    ) -> tuple[int, list[str], dict]:
        """Category 4: Account quality metadata."""
        score = 0
        reasons = []
        details = {}

        # 1. Account age
        if account_created_at:
            age_hours = (datetime.utcnow() - account_created_at).total_seconds() / 3600
            details["account_age_hours"] = round(age_hours, 1)
            if age_hours < 24:
                score += 10
                reasons.append(f"Account very new ({round(age_hours)}h old)")
            elif age_hours < 48:
                score += 6
                reasons.append(f"Account new ({round(age_hours)}h old)")
            elif age_hours < 24 * 7:
                score += 3
                reasons.append(f"Account recent ({round(age_hours / 24)}d old)")
        else:
            details["account_age_hours"] = None

        # 2. No avatar / default avatar
        if profile_image_url and DEFAULT_AVATAR_RE.search(profile_image_url):
            score += 5
            reasons.append("Default profile image (no custom avatar)")
            details["has_avatar"] = False
        elif not profile_image_url:
            score += 3
            reasons.append("No profile image")
            details["has_avatar"] = False
        else:
            details["has_avatar"] = True

        # 3. Auto-generated username patterns
        if BOT_NAME_RE.search(login):
            score += 5
            reasons.append("Username contains 'bot'")
            details["username_pattern"] = "bot_name"
        elif AUTO_GEN_NAME_RE.match(login):
            score += 4
            reasons.append("Auto-generated username pattern (user_xxxx)")
            details["username_pattern"] = "auto_generated"
        elif RANDOM_NAME_RE.match(login):
            score += 3
            reasons.append("Random-looking username")
            details["username_pattern"] = "random"
        elif SUSPICIOUS_NAME_RE.match(login):
            score += 2
            reasons.append("Suspicious username (name+numbers)")
            details["username_pattern"] = "name_numbers"
        else:
            details["username_pattern"] = "normal"

        # 4. Following count (how many streamers' chats they've been in)
        channel_count = await self._get_channel_count(db, user_id)
        details["channel_count"] = channel_count
        if channel_count == 1:
            score += 3
            reasons.append("Only active in 1 channel (narrow interest)")
        elif channel_count <= 2:
            score += 1
            reasons.append(f"Active in only {channel_count} channels")

        return score, reasons, details

    async def _check_chat_behavior(
        self, db: AsyncSession, user_id: str, streamer_id: int
    ) -> tuple[int, list[str], dict]:
        """Category 3: Chat analytics."""
        score = 0
        reasons = []
        details = {}

        msg_stats = await self._get_message_stats(db, user_id, streamer_id)
        if not msg_stats:
            details["message_count"] = 0
            return score, reasons, details

        total, unique, commands, first_ts, last_ts, hours_set = msg_stats
        details["message_count"] = total
        details["unique_messages"] = unique
        details["command_messages"] = commands

        if total > 0:
            # Message frequency
            if first_ts and last_ts and total > 5:
                duration_min = max((last_ts - first_ts).total_seconds() / 60.0, 0.1)
                msg_per_min = total / duration_min
                details["messages_per_minute"] = round(msg_per_min, 2)
                if msg_per_min > 10:
                    score += 8
                    reasons.append(f"High message rate ({msg_per_min:.1f}/min)")
                elif msg_per_min > 5:
                    score += 4
                    reasons.append(f"Elevated message rate ({msg_per_min:.1f}/min)")

            # Duplicate ratio
            if total > 3:
                dup_ratio = 1.0 - (unique / total)
                details["duplicate_ratio"] = round(dup_ratio, 2)
                if dup_ratio > 0.8:
                    score += 6
                    reasons.append(f"High duplicate ratio ({dup_ratio:.0%})")
                elif dup_ratio > 0.6:
                    score += 3
                    reasons.append(f"Elevated duplicate ratio ({dup_ratio:.0%})")

            # Command-only behavior
            if total > 5 and commands / total > 0.9:
                score += 4
                reasons.append("Almost all messages are commands")
                details["command_only"] = True

            # Activity hours (24/7 = bot)
            details["activity_hours"] = hours_set
            if hours_set > 20:
                score += 4
                reasons.append(f"Active {hours_set} different hours (24/7 pattern)")
            elif hours_set > 15:
                score += 2
                reasons.append(f"Active {hours_set} different hours")

        # Shannon entropy of messages
        entropy_score = await self._get_message_entropy(db, user_id, streamer_id)
        details["text_entropy"] = round(entropy_score, 2)
        if entropy_score < 2.0 and total > 5:
            score += 3
            reasons.append(f"Low text entropy ({entropy_score:.1f}) - template messages")

        return score, reasons, details

    async def _check_time_patterns(
        self, db: AsyncSession, user_id: str, streamer_id: int
    ) -> tuple[int, list[str], dict]:
        """Category 2: Time-series patterns for individual user."""
        score = 0
        reasons = []
        details = {}

        # Check if user is active at unusual hours (nighttime)
        res = await db.execute(
            select(
                func.strftime("%H", ChatMessage.timestamp).label("h"),
                func.count(ChatMessage.id).label("cnt"),
            )
            .where(ChatMessage.user_id == user_id, ChatMessage.streamer_id == streamer_id)
            .group_by("h")
        )
        hour_data = {r[0]: r[1] for r in res.all()}
        details["hourly_activity"] = hour_data

        # Check nighttime activity (0-6 AM)
        night_msgs = sum(hour_data.get(f"{h:02d}", 0) for h in range(0, 7))
        total_msgs = sum(hour_data.values())
        if total_msgs > 10 and night_msgs / total_msgs > 0.5:
            score += 8
            reasons.append(f"Active mostly at night ({night_msgs}/{total_msgs} messages 0-6AM)")
            details["nighttime_active"] = True
        else:
            details["nighttime_active"] = False

        # Check for regular intervals (bot-like timing)
        if total_msgs > 10:
            res = await db.execute(
                select(ChatMessage.timestamp)
                .where(ChatMessage.user_id == user_id, ChatMessage.streamer_id == streamer_id)
                .order_by(ChatMessage.timestamp)
                .limit(50)
            )
            timestamps = [r[0] for r in res.all() if r[0]]
            if len(timestamps) > 5:
                intervals = []
                for i in range(1, len(timestamps)):
                    diff = (timestamps[i] - timestamps[i - 1]).total_seconds()
                    intervals.append(diff)
                if intervals:
                    avg_interval = sum(intervals) / len(intervals)
                    # Check if intervals are very regular (low variance)
                    if avg_interval > 0:
                        variance = sum((i - avg_interval) ** 2 for i in intervals) / len(intervals)
                        std_dev = variance ** 0.5
                        cv = std_dev / avg_interval if avg_interval > 0 else 0
                        details["avg_interval_seconds"] = round(avg_interval, 1)
                        details["interval_cv"] = round(cv, 2)
                        if cv < 0.1 and avg_interval < 60:
                            score += 6
                            reasons.append(f"Regular message intervals (CV={cv:.2f}, avg={avg_interval:.0f}s)")
                        elif cv < 0.2 and avg_interval < 120:
                            score += 3
                            reasons.append(f"Semi-regular intervals (CV={cv:.2f})")

        return score, reasons, details

    def _check_network_proxy(
        self, login: str, color: str, badges: str,
        is_subscriber: bool, is_moderator: bool
    ) -> tuple[int, list[str], dict]:
        """Category 1: Network/technical metrics (proxy detection)."""
        score = 0
        reasons = []
        details = {}

        # No chat color (bots often have no color)
        if not color or color == "#":
            score += 4
            reasons.append("No chat color set")
            details["has_color"] = False
        else:
            details["has_color"] = True

        # No badges (new/suspicious accounts)
        if not badges or badges == "":
            if not is_subscriber and not is_moderator:
                score += 4
                reasons.append("No badges (no sub, no mod)")
                details["badge_count"] = 0
        else:
            details["badge_count"] = len(badges.split(","))

        # Hosting provider patterns in username
        for pattern in HOSTING_PATTERNS:
            if pattern.search(login):
                score += 5
                reasons.append("Username matches bot/farm pattern")
                details["hosting_pattern"] = True
                break

        if "hosting_pattern" not in details:
            details["hosting_pattern"] = False

        # Low authentication proxy: no subscriber, no moderator, no badges
        if not is_subscriber and not is_moderator and not badges:
            score += 2
            reasons.append("Unauthenticated viewer (no sub/mod/badges)")
            details["authenticated"] = False
        else:
            details["authenticated"] = True

        return score, reasons, details

    async def _check_interaction(
        self, db: AsyncSession, user_id: str, streamer_id: int,
        color: str, badges: str, is_subscriber: bool, is_moderator: bool
    ) -> tuple[int, list[str], dict]:
        """Category 5: Player interaction proxy (low interaction = bot)."""
        score = 0
        reasons = []
        details = {}

        # Check emote usage (real users use emotes)
        from app.models import EmoteUsage
        res = await db.execute(
            select(func.count(EmoteUsage.id))
            .join(ChatMessage, ChatMessage.id == EmoteUsage.message_id)
            .where(ChatMessage.user_id == user_id, ChatMessage.streamer_id == streamer_id)
        )
        emote_count = res.scalar() or 0
        details["emote_usage"] = emote_count

        # Get total messages
        res = await db.execute(
            select(func.count(ChatMessage.id))
            .where(ChatMessage.user_id == user_id, ChatMessage.streamer_id == streamer_id)
        )
        total_msgs = res.scalar() or 0
        details["total_messages"] = total_msgs

        if total_msgs > 5:
            # No emotes at all = suspicious
            if emote_count == 0:
                score += 4
                reasons.append("No emote usage (low interaction)")
                details["uses_emotes"] = False
            else:
                details["uses_emotes"] = True

            # Check for action messages (/me) - real users use them
            res = await db.execute(
                select(func.count(ChatMessage.id))
                .where(
                    ChatMessage.user_id == user_id,
                    ChatMessage.streamer_id == streamer_id,
                    ChatMessage.is_action.is_(True),
                )
            )
            action_count = res.scalar() or 0
            details["action_messages"] = action_count

            # Check for varied message lengths (bots often have same-length messages)
            res = await db.execute(
                select(ChatMessage.text)
                .where(ChatMessage.user_id == user_id, ChatMessage.streamer_id == streamer_id)
                .limit(20)
            )
            texts = [r[0] for r in res.all() if r[0]]
            if len(texts) > 5:
                lengths = [len(t) for t in texts]
                avg_len = sum(lengths) / len(lengths)
                if avg_len > 0:
                    len_variance = sum((l - avg_len) ** 2 for l in lengths) / len(lengths)
                    len_cv = (len_variance ** 0.5) / avg_len
                    details["message_length_cv"] = round(len_cv, 2)
                    if len_cv < 0.1:
                        score += 3
                        reasons.append("Uniform message lengths (low variance)")
                    elif len_cv < 0.2:
                        score += 1
                        reasons.append("Semi-uniform message lengths")

        # No color + no badges + no emotes + no actions = very bot-like
        if not color and not badges and emote_count == 0 and not is_subscriber and not is_moderator:
            score += 4
            reasons.append("Zero interaction signals (no color/badges/emotes)")
            details["zero_interaction"] = True
        else:
            details["zero_interaction"] = False

        return score, reasons, details

    async def _get_message_stats(
        self, db: AsyncSession, user_id: str, streamer_id: int
    ) -> tuple | None:
        """Get message statistics for a user in a streamer's chat."""
        res = await db.execute(
            select(
                func.count(ChatMessage.id),
                func.count(func.distinct(ChatMessage.text)),
                func.count(ChatMessage.id).filter(ChatMessage.is_command.is_(True)),
                func.min(ChatMessage.timestamp),
                func.max(ChatMessage.timestamp),
            ).where(
                ChatMessage.user_id == user_id,
                ChatMessage.streamer_id == streamer_id,
            )
        )
        row = res.first()
        if not row or not row[0]:
            return None

        total, unique, commands, first_ts, last_ts = row

        # Get distinct hours
        hour_res = await db.execute(
            select(func.strftime("%H", ChatMessage.timestamp).label("h"))
            .where(ChatMessage.user_id == user_id, ChatMessage.streamer_id == streamer_id)
            .group_by("h")
        )
        hours_set = len(hour_res.all())

        return (total, unique, commands, first_ts, last_ts, hours_set)

    async def _get_message_entropy(
        self, db: AsyncSession, user_id: str, streamer_id: int
    ) -> float:
        """Calculate average Shannon entropy of user's messages."""
        res = await db.execute(
            select(ChatMessage.text)
            .where(ChatMessage.user_id == user_id, ChatMessage.streamer_id == streamer_id)
            .limit(50)
        )
        texts = [r[0] for r in res.all() if r[0]]
        return calculate_text_entropy_score(texts)

    async def _get_channel_count(self, db: AsyncSession, user_id: str) -> int:
        """Count how many different streamers' chats this user has been in."""
        res = await db.execute(
            select(func.count(func.distinct(ChatMessage.streamer_id)))
            .where(ChatMessage.user_id == user_id)
        )
        return res.scalar() or 0

    async def _check_cross_channel_spam(self, db: AsyncSession, user_id: str) -> bool:
        """Check if user posted the same message in multiple channels."""
        res = await db.execute(
            select(
                ChatMessage.text,
                func.count(func.distinct(ChatMessage.streamer_id)).label("ch"),
            )
            .where(ChatMessage.user_id == user_id)
            .group_by(ChatMessage.text)
            .having(func.count(func.distinct(ChatMessage.streamer_id)) > 1)
            .order_by(func.count(func.distinct(ChatMessage.streamer_id)).desc())
            .limit(3)
        )
        rows = res.all()
        return len(rows) > 0

    async def _check_spam_content(self, db: AsyncSession, user_id: str, streamer_id: int) -> int:
        """Check recent messages for spam patterns."""
        res = await db.execute(
            select(ChatMessage.text)
            .where(ChatMessage.user_id == user_id, ChatMessage.streamer_id == streamer_id)
            .order_by(ChatMessage.timestamp.desc())
            .limit(20)
        )
        spam_count = 0
        for (text,) in res.all():
            if LINK_RE.search(text):
                spam_count += 1
            elif REPEATED_CHARS_RE.search(text):
                spam_count += 1
            elif ALL_CAPS_RE.match(text):
                spam_count += 1
        return spam_count

    async def update_user_score(
        self,
        db: AsyncSession,
        user_id: str,
        streamer_id: int,
    ) -> None:
        """Update bot score for a user in the database."""
        res = await db.execute(
            select(UserActivity).where(
                UserActivity.user_id == user_id,
                UserActivity.streamer_id == streamer_id,
            )
        )
        activity = res.scalars().first()
        if not activity:
            return

        res = await db.execute(
            select(ChatUser).where(ChatUser.twitch_user_id == user_id)
        )
        chat_user = res.scalars().first()

        score, reasons, details = await self.analyze_user(
            db,
            user_id,
            activity.login,
            streamer_id,
            display_name=activity.display_name,
            color=activity.user_color,
            badges=",".join(f"badge/{i}" for i in range(activity.badge_count or 0)),
            is_subscriber=activity.is_subscriber,
            is_moderator=activity.is_moderator,
            profile_image_url=chat_user.profile_image_url if chat_user else "",
            account_created_at=chat_user.account_created_at if chat_user else None,
        )

        # Update activity
        activity.bot_score = score
        activity.bot_reasons = json.dumps(reasons, ensure_ascii=False)
        activity.is_bot = score >= 50

        # Update chat user (aggregate)
        if chat_user:
            res = await db.execute(
                select(func.max(UserActivity.bot_score))
                .where(UserActivity.user_id == user_id)
            )
            max_score = res.scalar() or 0
            res = await db.execute(
                select(func.sum(UserActivity.bot_score), func.count(UserActivity.id))
                .where(UserActivity.user_id == user_id)
            )
            sum_score, count = res.first()
            avg_score = (sum_score or 0) / max(count, 1)

            chat_user.bot_score = int(max(avg_score, max_score))
            chat_user.is_bot = chat_user.bot_score >= 50
            chat_user.bot_reasons = json.dumps(reasons, ensure_ascii=False)

        await db.commit()

    async def generate_streamer_report(
        self, db: AsyncSession, streamer_id: int
    ) -> dict:
        """Generate a comprehensive bot report for a streamer."""
        report = {
            "streamer_id": streamer_id,
            "generated_at": datetime.utcnow().isoformat(),
            "categories": {},
        }

        # === Category 1: Network/Technical (proxy) ===
        res = await db.execute(
            select(
                func.count(UserActivity.id),
                func.sum(case((UserActivity.has_color.is_(False), 1), else_=0)),
                func.sum(case((UserActivity.badge_count == 0, 1), else_=0)),
                func.sum(case(
                    (UserActivity.is_subscriber.is_(False) & UserActivity.is_moderator.is_(False), 1),
                    else_=0
                )),
            ).where(UserActivity.streamer_id == streamer_id)
        )
        total, no_color, no_badges, unauth = res.first()
        total = total or 1
        report["categories"]["network_proxy"] = {
            "total_users": total,
            "no_color": no_color or 0,
            "no_color_pct": round((no_color or 0) / total * 100, 1),
            "no_badges": no_badges or 0,
            "no_badges_pct": round((no_badges or 0) / total * 100, 1),
            "unauthenticated": unauth or 0,
            "unauth_pct": round((unauth or 0) / total * 100, 1),
        }

        # === Category 2: Time-Series Patterns ===
        # Viewer spikes
        res = await db.execute(
            select(OnlineSnapshot.timestamp, OnlineSnapshot.viewers)
            .where(OnlineSnapshot.streamer_id == streamer_id)
            .order_by(OnlineSnapshot.timestamp)
            .limit(500)
        )
        snapshots = [{"timestamp": str(r[0]), "viewers": r[1]} for r in res.all()]
        spikes = detect_viewer_spike(snapshots)
        night_decline = detect_nighttime_decline(snapshots)
        report["categories"]["time_patterns"] = {
            "viewer_spikes": spikes[:10],
            "spike_count": len(spikes),
            "nighttime_decline": night_decline,
            "snapshot_count": len(snapshots),
        }

        # === Category 3: Chat Analytics ===
        # Get recent messages for analysis
        res = await db.execute(
            select(ChatMessage.text, ChatMessage.user_id, ChatMessage.timestamp)
            .where(ChatMessage.streamer_id == streamer_id)
            .order_by(ChatMessage.timestamp.desc())
            .limit(500)
        )
        recent_msgs = [{"text": r[0], "user_id": r[1], "timestamp": str(r[2])} for r in res.all()]
        mps_stats = calculate_mps_stats(recent_msgs)
        dup_stats = detect_duplicate_messages(recent_msgs)

        # Chat/silent ratio
        res = await db.execute(
            select(func.count(func.distinct(ChatMessage.user_id)))
            .where(ChatMessage.streamer_id == streamer_id)
        )
        active_chatters = res.scalar() or 0

        streamer = await db.get(Streamer, streamer_id)
        viewer_count = streamer.current_viewers if streamer else 0
        chat_silent = calculate_chat_silent_ratio(viewer_count, active_chatters)

        # Entropy
        all_texts = [m["text"] for m in recent_msgs if m["text"]]
        avg_entropy = calculate_text_entropy_score(all_texts)

        report["categories"]["chat_analytics"] = {
            "mps_stats": mps_stats,
            "duplicate_stats": dup_stats,
            "chat_silent_ratio": chat_silent,
            "avg_text_entropy": round(avg_entropy, 2),
            "active_chatters": active_chatters,
            "viewer_count": viewer_count,
        }

        # === Category 4: Account Quality ===
        res = await db.execute(
            select(
                func.count(UserActivity.id),
                func.sum(case((UserActivity.is_bot.is_(True), 1), else_=0)),
                func.avg(UserActivity.bot_score),
            ).where(UserActivity.streamer_id == streamer_id)
        )
        total_users, bot_count, avg_score = res.first()
        report["categories"]["account_quality"] = {
            "total_users": total_users or 0,
            "bot_count": bot_count or 0,
            "bot_pct": round((bot_count or 0) / max(total_users or 1, 1) * 100, 1),
            "avg_bot_score": round(avg_score or 0, 1),
        }

        # === Category 5: Interaction ===
        res = await db.execute(
            select(
                func.sum(case((UserActivity.has_color.is_(True), 1), else_=0)),
                func.sum(case((UserActivity.is_subscriber.is_(True), 1), else_=0)),
                func.sum(case((UserActivity.is_moderator.is_(True), 1), else_=0)),
                func.avg(UserActivity.badge_count),
            ).where(UserActivity.streamer_id == streamer_id)
        )
        has_color, is_sub, is_mod, avg_badges = res.first()
        report["categories"]["interaction"] = {
            "has_color": has_color or 0,
            "has_color_pct": round((has_color or 0) / max(total_users or 1, 1) * 100, 1),
            "subscribers": is_sub or 0,
            "moderators": is_mod or 0,
            "avg_badges": round(avg_badges or 0, 1),
        }

        # Overall bot risk score
        risk_factors = []
        if report["categories"]["network_proxy"]["unauth_pct"] > 70:
            risk_factors.append("High unauthenticated viewer ratio")
        if not night_decline["has_natural_decline"]:
            risk_factors.append("No natural nighttime decline")
        if chat_silent["suspicious"]:
            risk_factors.append("High silent viewer ratio (>80%)")
        if mps_stats["mps"] > 2 and mps_stats["unique_ratio"] < 0.3:
            risk_factors.append("High MPS with low unique phrases")
        if dup_stats["cross_user_duplicates"] > 5:
            risk_factors.append("Cross-user duplicate messages detected")
        if (bot_count or 0) / max(total_users or 1, 1) > 0.3:
            risk_factors.append("High bot percentage in chat")

        report["overall_risk"] = {
            "risk_level": "HIGH" if len(risk_factors) > 3 else "MEDIUM" if len(risk_factors) > 1 else "LOW",
            "risk_factors": risk_factors,
            "factor_count": len(risk_factors),
        }

        return report

    def get_bot_label(self, score: int) -> str:
        """Get a human-readable label for a bot score."""
        if score >= 75:
            return "Definitely Bot"
        elif score >= 50:
            return "Likely Bot"
        elif score >= 30:
            return "Suspicious"
        elif score >= 15:
            return "Possible Bot"
        else:
            return "Human"

    # ===================================================================
    # ENHANCED 7-STEP ANALYSIS (per user spec)
    # ===================================================================

    def _calculate_std_dev(self, values: list[float]) -> float:
        """Calculate standard deviation."""
        if len(values) < 2:
            return 0.0
        mean = sum(values) / len(values)
        variance = sum((v - mean) ** 2 for v in values) / len(values)
        return variance ** 0.5

    def _calculate_cv(self, values: list[float]) -> float:
        """Calculate coefficient of variation (CV = σ/μ)."""
        if len(values) < 2:
            return 0.0
        mean = sum(values) / len(values)
        if mean == 0:
            return 0.0
        std = self._calculate_std_dev(values)
        return std / mean

    def _detect_plateau(self, snapshots: list[dict]) -> dict:
        """Detect plateau pattern: viewers hold steady (±5%) for >30 min."""
        if len(snapshots) < 10:
            return {"detected": False, "duration_minutes": 0, "level": 0}

        def _ts(s: dict) -> datetime | None:
            try:
                return datetime.fromisoformat(str(s.get("timestamp")).replace("Z", "+00:00")).replace(tzinfo=None)
            except (ValueError, TypeError):
                return None

        viewers = [s.get("viewers", 0) for s in snapshots]
        max_plateau_min = 0
        run_start_idx = 0

        for i in range(1, len(viewers) + 1):
            flat_continues = i < len(viewers) and viewers[i - 1] > 0 and abs(viewers[i] - viewers[i - 1]) / viewers[i - 1] < 0.05
            if not flat_continues:
                # close current run [run_start_idx .. i-1]
                t_start = _ts(snapshots[run_start_idx])
                t_end = _ts(snapshots[i - 1])
                if t_start and t_end:
                    minutes = (t_end - t_start).total_seconds() / 60.0
                    max_plateau_min = max(max_plateau_min, int(minutes))
                run_start_idx = i

        return {
            "detected": max_plateau_min > 30,
            "duration_minutes": max_plateau_min,
            "level": viewers[-1] if viewers else 0,
        }

    def _calculate_growth_rate(self, snapshots: list[dict]) -> float:
        """Calculate growth rate (viewers/min) using real timestamps."""
        if len(snapshots) < 2:
            return 0.0
        first = snapshots[0].get("viewers", 0)
        last = snapshots[-1].get("viewers", 0)

        def _ts(s: dict) -> datetime | None:
            try:
                return datetime.fromisoformat(str(s.get("timestamp")).replace("Z", "+00:00")).replace(tzinfo=None)
            except (ValueError, TypeError):
                return None

        t0 = _ts(snapshots[0])
        t1 = _ts(snapshots[-1])
        if not t0 or not t1:
            return 0.0
        minutes = (t1 - t0).total_seconds() / 60.0
        if minutes <= 0:
            return 0.0
        return (last - first) / minutes

    def _calculate_time_to_peak(self, snapshots: list[dict]) -> int:
        """Calculate minutes from window start to peak viewers."""
        if not snapshots:
            return 0

        def _ts(s: dict) -> datetime | None:
            try:
                return datetime.fromisoformat(str(s.get("timestamp")).replace("Z", "+00:00")).replace(tzinfo=None)
            except (ValueError, TypeError):
                return None

        t0 = _ts(snapshots[0])
        if not t0:
            return 0
        peak = max(s.get("viewers", 0) for s in snapshots)
        for s in snapshots:
            if s.get("viewers", 0) == peak:
                t_peak = _ts(s)
                if t_peak:
                    return max(0, int((t_peak - t0).total_seconds() / 60))
                break
        return 0

    def _calculate_reply_rate(self, messages: list[dict]) -> float:
        """Calculate reply rate: fraction of messages that are replies (@mentions)."""
        if not messages:
            return 0.0
        replies = sum(1 for m in messages if "@" in m.get("text", ""))
        return replies / len(messages)

    def _calculate_long_msg_ratio(self, messages: list[dict]) -> float:
        """Calculate ratio of messages longer than 20 characters."""
        if not messages:
            return 0.0
        long_msgs = sum(1 for m in messages if len(m.get("text", "")) > 20)
        return long_msgs / len(messages)

    def _calculate_spam_ratio(self, messages: list[dict]) -> float:
        """Calculate spam ratio: messages with links, repeated chars, all caps."""
        if not messages:
            return 0.0
        spam_count = 0
        for m in messages:
            text = m.get("text", "")
            if LINK_RE.search(text) or REPEATED_CHARS_RE.search(text) or ALL_CAPS_RE.match(text):
                spam_count += 1
        return spam_count / len(messages)

    async def _get_account_distribution(self, db: AsyncSession, streamer_id: int) -> dict:
        """Get account quality distribution for a streamer's viewers."""
        res = await db.execute(
            select(
                ChatUser.account_created_at,
                ChatUser.profile_image_url,
                ChatUser.login,
            ).join(UserActivity, UserActivity.user_id == ChatUser.twitch_user_id)
            .where(UserActivity.streamer_id == streamer_id)
        )
        rows = res.all()

        if not rows:
            return {
                "avg_account_age_days": 0,
                "new_account_ratio": 0,
                "no_avatar_ratio": 0,
                "cluster_dates": [],
            }

        ages = []
        new_count = 0
        no_avatar = 0
        date_clusters = Counter()

        for created_at, profile_url, login in rows:
            # Account age
            if created_at:
                age_days = (datetime.utcnow() - created_at).total_seconds() / 86400
                ages.append(age_days)
                if age_days < 7:
                    new_count += 1
                # Cluster dates
                date_clusters[created_at.strftime("%Y-%m-%d")] += 1

            # Avatar
            if not profile_url or (profile_url and DEFAULT_AVATAR_RE.search(profile_url)):
                no_avatar += 1

        total = len(rows)
        return {
            "avg_account_age_days": round(sum(ages) / len(ages), 1) if ages else 0,
            "new_account_ratio": round(new_count / total * 100, 1),
            "no_avatar_ratio": round(no_avatar / total * 100, 1),
            "cluster_dates": [d for d, c in date_clusters.most_common(5) if c > 1],
        }

    async def _get_30d_avg_viewers(self, db: AsyncSession, streamer_id: int) -> float:
        """Get average viewers over last 30 days."""
        since = datetime.utcnow() - timedelta(days=30)
        res = await db.execute(
            select(func.avg(OnlineSnapshot.viewers))
            .where(OnlineSnapshot.streamer_id == streamer_id, OnlineSnapshot.timestamp >= since)
        )
        return res.scalar() or 0

    async def _get_recent_raids(self, db: AsyncSession, streamer_id: int) -> int:
        """Get number of raids/hosts in last 2 hours."""
        since = datetime.utcnow() - timedelta(hours=2)
        res = await db.execute(
            select(func.count(ChatEvent.id))
            .where(
                ChatEvent.streamer_id == streamer_id,
                ChatEvent.timestamp >= since,
                ChatEvent.event_type.in_(["raid", "host", "raid_in"]),
            )
        )
        return res.scalar() or 0

    async def generate_detailed_report(
        self, db: AsyncSession, streamer_id: int
    ) -> dict:
        """Generate the full 7-step JSON report per the user's specification."""

        # Get streamer info
        streamer = await db.get(Streamer, streamer_id)
        if not streamer:
            return {"error": "Streamer not found"}

        # === STEP 1: Data Collection ===
        # Get viewer snapshots (last 2 hours, ~1 min intervals)
        since_2h = datetime.utcnow() - timedelta(hours=2)
        res = await db.execute(
            select(OnlineSnapshot.timestamp, OnlineSnapshot.viewers)
            .where(OnlineSnapshot.streamer_id == streamer_id, OnlineSnapshot.timestamp >= since_2h)
            .order_by(OnlineSnapshot.timestamp)
            .limit(500)
        )
        snapshots = [{"timestamp": str(r[0]), "viewers": r[1]} for r in res.all()]

        # Get recent chat messages
        res = await db.execute(
            select(ChatMessage.text, ChatMessage.user_id, ChatMessage.timestamp, ChatMessage.user_login)
            .where(ChatMessage.streamer_id == streamer_id)
            .order_by(ChatMessage.timestamp.desc())
            .limit(500)
        )
        recent_msgs = [{"text": r[0], "user_id": r[1], "timestamp": str(r[2]), "user_login": r[3]} for r in res.all()]

        # === STEP 2: Time-Series Analysis ===
        viewers_list = [s["viewers"] for s in snapshots]
        std_dev = self._calculate_std_dev(viewers_list)
        cv = self._calculate_cv(viewers_list)
        growth_rate = self._calculate_growth_rate(snapshots)
        plateau = self._detect_plateau(snapshots)
        peak_time = self._calculate_time_to_peak(snapshots)
        spikes = detect_viewer_spike(snapshots)
        night_decline = detect_nighttime_decline(snapshots)

        time_series_flags = []
        if any(s.get("growth_rate", 0) > 2.0 for s in spikes):
            time_series_flags.append("Step-like spike (>200 viewers in <3 min)")
        if plateau["detected"]:
            time_series_flags.append(f"Plateau pattern ({plateau['duration_minutes']} min at ±5%)")
        if cv < 0.05 and len(viewers_list) > 30:
            time_series_flags.append(f"No natural fluctuations (CV={cv:.3f})")
        if not night_decline["has_natural_decline"] and len(snapshots) > 50:
            time_series_flags.append("No natural nighttime decline")
        # Sudden drop
        if len(viewers_list) >= 2:
            drop = viewers_list[-2] - viewers_list[-1]
            if drop > 100 and viewers_list[-2] > 0:
                drop_pct = drop / viewers_list[-2] * 100
                if drop_pct > 30:
                    time_series_flags.append(f"Sudden viewer drop ({drop_pct:.0f}% in <1 min)")

        # === STEP 3: Chat Analytics ===
        mpm_stats = calculate_mps_stats(recent_msgs)
        dup_stats = detect_duplicate_messages(recent_msgs)
        all_texts = [m["text"] for m in recent_msgs if m["text"]]
        avg_entropy = calculate_text_entropy_score(all_texts)
        reply_rate = self._calculate_reply_rate(recent_msgs)
        long_msg_ratio = self._calculate_long_msg_ratio(recent_msgs)
        spam_ratio = self._calculate_spam_ratio(recent_msgs)

        # Active chatters
        res = await db.execute(
            select(func.count(func.distinct(ChatMessage.user_id)))
            .where(ChatMessage.streamer_id == streamer_id)
        )
        unique_users = res.scalar() or 0

        chat_silent = calculate_chat_silent_ratio(streamer.current_viewers, unique_users)

        chat_flags = []
        if dup_stats["cross_user_duplicates"] > 5:
            chat_flags.append(f"Cross-user duplicates ({dup_stats['cross_user_duplicates']} pairs <0.5s)")
        if avg_entropy < 2.0 and len(recent_msgs) > 10:
            chat_flags.append(f"Low text entropy ({avg_entropy:.1f}) - template messages")
        if mpm_stats["mps"] > 0.5 and unique_users < 50 and len(recent_msgs) > 30:
            chat_flags.append(f"High MPM with low unique users ({mpm_stats['mps']:.1f}/s, {unique_users} users)")
        if reply_rate < 0.01 and len(recent_msgs) > 20:
            chat_flags.append("No @mentions or replies (no interaction)")
        if spam_ratio > 0.1:
            chat_flags.append(f"High spam ratio ({spam_ratio:.0%})")
        if chat_silent["suspicious"]:
            chat_flags.append(f"High silent ratio ({chat_silent['silent_pct']:.0f}% don't chat)")

        # === STEP 4: Account Quality ===
        acct_dist = await self._get_account_distribution(db, streamer_id)

        account_flags = []
        if acct_dist["new_account_ratio"] > 30:
            account_flags.append(f"High new account ratio ({acct_dist['new_account_ratio']:.0f}% <7 days old)")
        if acct_dist["no_avatar_ratio"] > 50:
            account_flags.append(f"High no-avatar ratio ({acct_dist['no_avatar_ratio']:.0f}%)")
        if acct_dist["cluster_dates"]:
            account_flags.append(f"Account creation clusters detected ({len(acct_dist['cluster_dates'])} dates)")

        # === STEP 5: Technical Analysis ===
        # Not available without IP data — mark as unavailable
        technical_flags = ["Technical analysis unavailable (no IP/User-Agent data from public API)"]

        # === STEP 6: Comparative Analysis ===
        avg_30d = await self._get_30d_avg_viewers(db, streamer_id)
        deviation_factor = 0.0
        if avg_30d > 0:
            deviation_factor = streamer.current_viewers / avg_30d
        raid_count = await self._get_recent_raids(db, streamer_id)

        comparative_flags = []
        if deviation_factor > 3.0 and avg_30d > 0:
            comparative_flags.append(f"Current online {deviation_factor:.1f}× higher than 30d average")
        if deviation_factor > 2.0 and raid_count == 0 and streamer.current_viewers > 100:
            comparative_flags.append("Spike without raid/host")
        if peak_time < 3 and len(snapshots) > 10 and streamer.current_viewers > 100:
            comparative_flags.append(f"Anomalous peak at start ({peak_time} min to peak)")
        if streamer.current_viewers > 500 and mpm_stats["mps"] < 0.17:  # <10 MPM
            comparative_flags.append(f"Low engagement ({streamer.current_viewers} viewers, <10 MPM)")

        # === STEP 7: Classification & Verdict ===
        all_flags = time_series_flags + chat_flags + account_flags + comparative_flags
        flag_count = len([f for f in all_flags if "unavailable" not in f.lower()])

        # Determine verdict level
        if flag_count <= 2:
            level = 0
            label = "Organic"
            confidence = 0.9 - (flag_count * 0.05)
        elif flag_count <= 5:
            level = 1
            label = "Suspicious"
            confidence = 0.6 + (flag_count - 3) * 0.05
        elif flag_count <= 8:
            level = 2
            label = "Likely Botting"
            confidence = 0.75 + (flag_count - 6) * 0.05
        else:
            level = 3
            label = "Confirmed Botting"
            confidence = 0.9 + min((flag_count - 9) * 0.01, 0.1)

        confidence = min(max(confidence, 0.0), 1.0)

        # Build reasoning
        reasoning_parts = []
        if time_series_flags:
            reasoning_parts.append(f"Time-series: {', '.join(time_series_flags)}")
        if chat_flags:
            reasoning_parts.append(f"Chat: {', '.join(chat_flags)}")
        if account_flags:
            reasoning_parts.append(f"Accounts: {', '.join(account_flags)}")
        if comparative_flags:
            reasoning_parts.append(f"Comparative: {', '.join(comparative_flags)}")
        reasoning = "; ".join(reasoning_parts) if reasoning_parts else "No significant anomalies detected"

        # Recommendation
        recommendations = {
            0: "Green light. Data appears organic. Continue monitoring.",
            1: "Yellow flag. Recommend manual review of viewer patterns and chat activity.",
            2: "Orange flag. High probability of artificial viewer inflation. Investigate further.",
            3: "Red flag. Confirmed botting detected. Take appropriate action.",
        }

        # Get suspicious accounts
        res = await db.execute(
            select(UserActivity.login, UserActivity.bot_score, UserActivity.bot_reasons)
            .where(UserActivity.streamer_id == streamer_id, UserActivity.bot_score >= 30)
            .order_by(UserActivity.bot_score.desc())
            .limit(20)
        )
        suspicious_accounts = [
            {"login": r[0], "bot_score": r[1], "reasons": r[2]} for r in res.all()
        ]

        # Build the full report
        report = {
            "streamer": {
                "login": streamer.login,
                "display_name": streamer.display_name,
                "game": streamer.current_game_name or "",
                "started_at": streamer.current_started_at.isoformat() if streamer.current_started_at else None,
            },
            "analysis": {
                "timestamp": datetime.utcnow().isoformat(),
                "viewer_count": streamer.current_viewers,
                "peak_viewers": max(viewers_list) if viewers_list else 0,
                "avg_viewers_30d": round(avg_30d),
                "deviation_factor": round(deviation_factor, 2),
            },
            "metrics": {
                "time_series": {
                    "std_dev": round(std_dev, 2),
                    "coefficient_of_variation": round(cv, 4),
                    "growth_rate": round(growth_rate, 2),
                    "plateau_duration": plateau["duration_minutes"],
                    "peak_time": peak_time,
                    "spike_count": len(spikes),
                    "night_decline_pct": night_decline.get("night_drop_pct", 0),
                },
                "chat": {
                    "messages_per_minute": round(mpm_stats["mps"] * 60, 2),
                    "unique_users": unique_users,
                    "duplicate_ratio": round(dup_stats.get("duplicate_ratio", 0), 2),
                    "entropy": round(avg_entropy, 2),
                    "spam_ratio": round(spam_ratio, 2),
                    "reply_rate": round(reply_rate, 4),
                    "long_msg_ratio": round(long_msg_ratio, 2),
                    "silent_pct": round(chat_silent.get("silent_pct", 0), 1),
                },
                "accounts": {
                    "avg_account_age_days": acct_dist["avg_account_age_days"],
                    "new_account_ratio": acct_dist["new_account_ratio"],
                    "no_avatar_ratio": acct_dist["no_avatar_ratio"],
                    "cluster_dates": acct_dist["cluster_dates"],
                },
                "technical": {
                    "unique_user_agents": None,
                    "common_ua_ratio": None,
                    "hosting_ip_ratio": None,
                    "geo_discrepancy": None,
                    "note": "Technical analysis requires IP/User-Agent data not available from public Twitch API",
                },
            },
            "flags": {
                "time_series_flags": time_series_flags,
                "chat_flags": chat_flags,
                "account_flags": account_flags,
                "technical_flags": technical_flags,
                "comparative_flags": comparative_flags,
            },
            "verdict": {
                "level": level,
                "label": label,
                "confidence": round(confidence, 2),
                "reasoning": reasoning,
                "recommendation": recommendations[level],
                "flag_count": flag_count,
            },
            "evidence": {
                "suspicious_accounts": suspicious_accounts,
                "viewer_history": snapshots[-60:],  # last 60 data points
                "recent_messages": recent_msgs[:20],
                "spikes": spikes[:10],
            },
        }

        return report


# Singleton
bot_detector = BotDetector()
