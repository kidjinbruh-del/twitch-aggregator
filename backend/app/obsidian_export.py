"""Obsidian-format export service.

Generates markdown files with wiki-links that can be imported into Obsidian
as a connected knowledge base of bot detection data.
"""
from __future__ import annotations

import json
from datetime import datetime
from io import StringIO
from typing import Any

from sqlalchemy import select, func, case
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ChatUser, UserActivity, Streamer, ChatMessage, ChatEvent,
    OnlineSnapshot, StreamSession, Command, EmoteUsage,
)
from app.bot_detector import bot_detector


async def export_obsidian_archive(db: AsyncSession) -> str:
    """Generate a complete Obsidian vault as a single markdown file.
    
    Returns a multi-document markdown string with --- separators between files.
    Each section starts with # filename.md header.
    """
    out = StringIO()
    
    # === Index file ===
    out.write("# index.md\n\n")
    out.write("# Twitch Bot Detection Archive\n\n")
    out.write(f"Generated: {datetime.utcnow().isoformat()}\n\n")
    
    # Get all streamers
    res = await db.execute(select(Streamer).order_by(Streamer.display_name))
    streamers = res.scalars().all()
    
    out.write("## Streamers\n\n")
    for s in streamers:
        out.write(f"- [[streamer_{s.login}]] — {s.display_name}\n")
    
    out.write("\n## Detected Bots\n\n")
    res = await db.execute(
        select(ChatUser)
        .where(ChatUser.is_bot.is_(True))
        .order_by(ChatUser.bot_score.desc())
    )
    bots = res.scalars().all()
    for b in bots:
        out.write(f"- [[user_{b.login}]] — Score: {b.bot_score}\n")
    
    out.write("\n---\n\n")
    
    # === Per-streamer files ===
    for s in streamers:
        out.write(f"# streamer_{s.login}.md\n\n")
        out.write(f"# {s.display_name}\n\n")
        out.write(f"- **Login:** {s.login}\n")
        out.write(f"- **Twitch ID:** {s.twitch_id}\n")
        out.write(f"- **Live:** {'Yes' if s.is_live else 'No'}\n")
        out.write(f"- **Current Viewers:** {s.current_viewers}\n")
        out.write(f"- **Game:** {s.current_game_name or 'N/A'}\n")
        out.write(f"- **Description:** {s.description or 'N/A'}\n\n")
        
        # Bot stats
        res = await db.execute(
            select(
                func.count(UserActivity.id),
                func.sum(case((UserActivity.is_bot.is_(True), 1), else_=0)),
                func.avg(UserActivity.bot_score),
            ).where(UserActivity.streamer_id == s.id)
        )
        total_users, bot_count, avg_score = res.first()
        
        out.write("## Bot Detection Summary\n\n")
        out.write(f"- **Total Users:** {total_users or 0}\n")
        out.write(f"- **Bots Detected:** {bot_count or 0}\n")
        out.write(f"- **Bot Percentage:** {round((bot_count or 0) / max(total_users or 1, 1) * 100, 1)}%\n")
        out.write(f"- **Average Bot Score:** {round(avg_score or 0, 1)}\n\n")
        
        # Top bots in this channel
        res = await db.execute(
            select(UserActivity)
            .where(UserActivity.streamer_id == s.id, UserActivity.bot_score > 0)
            .order_by(UserActivity.bot_score.desc())
            .limit(20)
        )
        top_bots = res.scalars().all()
        
        if top_bots:
            out.write("## Top Bots\n\n")
            out.write("| User | Score | Messages | Reasons |\n")
            out.write("|------|-------|----------|---------|\n")
            for a in top_bots:
                reasons = ""
                try:
                    reasons = ", ".join(json.loads(a.bot_reasons or "[]")[:3])
                except:
                    pass
                out.write(f"| [[user_{a.login}]] | {a.bot_score} | {a.message_count} | {reasons} |\n")
            out.write("\n")
        
        # Recent messages
        res = await db.execute(
            select(ChatMessage)
            .where(ChatMessage.streamer_id == s.id)
            .order_by(ChatMessage.timestamp.desc())
            .limit(20)
        )
        recent = res.scalars().all()
        
        if recent:
            out.write("## Recent Chat Messages\n\n")
            for m in recent:
                ts = m.timestamp.isoformat() if m.timestamp else ""
                out.write(f"- **{m.user_display}** ({ts}): {m.text}\n")
            out.write("\n")
        
        # Sessions
        res = await db.execute(
            select(StreamSession)
            .where(StreamSession.streamer_id == s.id)
            .order_by(StreamSession.started_at.desc())
            .limit(10)
        )
        sessions = res.scalars().all()
        
        if sessions:
            out.write("## Stream Sessions\n\n")
            out.write("| Date | Game | Peak | Avg | Duration |\n")
            out.write("|------|------|------|-----|----------|\n")
            for sess in sessions:
                date = sess.started_at.isoformat() if sess.started_at else ""
                dur = f"{sess.duration_seconds}s" if sess.duration_seconds else "ongoing"
                out.write(f"| {date} | {sess.game_name or ''} | {sess.peak_viewers or 0} | {sess.avg_viewers or 0} | {dur} |\n")
            out.write("\n")
        
        out.write("---\n\n")
    
    # === Per-bot files ===
    res = await db.execute(
        select(ChatUser)
        .where(ChatUser.bot_score > 0)
        .order_by(ChatUser.bot_score.desc())
        .limit(100)
    )
    all_bots = res.scalars().all()
    
    for b in all_bots:
        out.write(f"# user_{b.login}.md\n\n")
        out.write(f"# {b.display_name}\n\n")
        out.write(f"- **Login:** {b.login}\n")
        out.write(f"- **Twitch ID:** {b.twitch_user_id}\n")
        out.write(f"- **Bot Score:** {b.bot_score}\n")
        out.write(f"- **Is Bot:** {'Yes' if b.is_bot else 'No'}\n")
        out.write(f"- **Total Messages:** {b.total_messages}\n")
        out.write(f"- **Total Channels:** {b.total_channels}\n")
        
        if b.first_seen:
            out.write(f"- **First Seen:** {b.first_seen.isoformat()}\n")
        if b.last_seen:
            out.write(f"- **Last Seen:** {b.last_seen.isoformat()}\n")
        if b.account_created_at:
            out.write(f"- **Account Created:** {b.account_created_at.isoformat()}\n")
        
        # Bot reasons
        if b.bot_reasons:
            try:
                reasons = json.loads(b.bot_reasons)
                out.write("\n## Detection Reasons\n\n")
                for r in reasons:
                    out.write(f"- {r}\n")
            except:
                pass
        
        # Per-streamer activity
        res2 = await db.execute(
            select(UserActivity, Streamer.login, Streamer.display_name)
            .join(Streamer, Streamer.id == UserActivity.streamer_id)
            .where(UserActivity.user_id == b.twitch_user_id)
            .order_by(UserActivity.message_count.desc())
        )
        activities = res2.all()
        
        if activities:
            out.write("\n## Activity by Channel\n\n")
            out.write("| Streamer | Messages | Score | Bot | Sub | Mod |\n")
            out.write("|----------|----------|-------|-----|-----|-----|\n")
            for act, s_login, s_display in activities:
                out.write(f"| [[streamer_{s_login}]] | {act.message_count} | {act.bot_score} | {'Yes' if act.is_bot else 'No'} | {'Yes' if act.is_subscriber else 'No'} | {'Yes' if act.is_moderator else 'No'} |\n")
            out.write("\n")
        
        # Recent messages
        res2 = await db.execute(
            select(ChatMessage, Streamer.login)
            .join(Streamer, Streamer.id == ChatMessage.streamer_id)
            .where(ChatMessage.user_id == b.twitch_user_id)
            .order_by(ChatMessage.timestamp.desc())
            .limit(20)
        )
        msgs = res2.all()
        
        if msgs:
            out.write("\n## Recent Messages\n\n")
            for m, s_login in msgs:
                ts = m.timestamp.isoformat() if m.timestamp else ""
                out.write(f"- ({ts}) in [[streamer_{s_login}]]: {m.text}\n")
            out.write("\n")
        
        out.write("---\n\n")
    
    return out.getvalue()


async def export_obsidian_streamer(db: AsyncSession, streamer_id: int) -> str:
    """Generate Obsidian markdown for a single streamer."""
    streamer = await db.get(Streamer, streamer_id)
    if not streamer:
        return "# Error: Streamer not found"
    
    out = StringIO()
    out.write(f"# streamer_{streamer.login}.md\n\n")
    out.write(f"# {streamer.display_name}\n\n")
    out.write(f"- **Login:** {streamer.login}\n")
    out.write(f"- **Twitch ID:** {streamer.twitch_id}\n")
    out.write(f"- **Live:** {'Yes' if streamer.is_live else 'No'}\n")
    out.write(f"- **Current Viewers:** {streamer.current_viewers}\n")
    out.write(f"- **Game:** {streamer.current_game_name or 'N/A'}\n")
    out.write(f"- **Description:** {streamer.description or 'N/A'}\n\n")
    
    # Generate full bot report
    report = await bot_detector.generate_streamer_report(db, streamer_id)
    
    out.write("## Bot Detection Report\n\n")
    out.write(f"- **Risk Level:** {report.get('overall_risk', {}).get('risk_level', 'UNKNOWN')}\n")
    out.write(f"- **Risk Factors:** {', '.join(report.get('overall_risk', {}).get('risk_factors', []))}\n\n")
    
    cats = report.get('categories', {})
    
    for cat_name, cat_data in cats.items():
        out.write(f"### {cat_name.replace('_', ' ').title()}\n\n")
        if isinstance(cat_data, dict):
            for k, v in cat_data.items():
                if isinstance(v, (str, int, float, bool)):
                    out.write(f"- **{k}:** {v}\n")
                elif isinstance(v, dict):
                    out.write(f"- **{k}:**\n")
                    for k2, v2 in v.items():
                        if isinstance(v2, (str, int, float, bool)):
                            out.write(f"  - {k2}: {v2}\n")
        out.write("\n")
    
    # Top bots
    res = await db.execute(
        select(UserActivity)
        .where(UserActivity.streamer_id == streamer_id, UserActivity.bot_score > 0)
        .order_by(UserActivity.bot_score.desc())
        .limit(50)
    )
    top_bots = res.scalars().all()
    
    if top_bots:
        out.write("## All Detected Bots\n\n")
        out.write("| User | Score | Messages | Reasons |\n")
        out.write("|------|-------|----------|---------|\n")
        for a in top_bots:
            reasons = ""
            try:
                reasons = ", ".join(json.loads(a.bot_reasons or "[]")[:3])
            except:
                pass
            out.write(f"| [[user_{a.login}]] | {a.bot_score} | {a.message_count} | {reasons} |\n")
        out.write("\n")
    
    return out.getvalue()