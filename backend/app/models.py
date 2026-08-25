"""SQLAlchemy ORM models for the Twitch aggregator.

Schema overview
---------------
streamers            - tracked Twitch channels (profile + status + settings)
stream_sessions      - one row per live session (start/end/peak/game)
online_snapshots     - periodic viewer count samples for charts
chat_messages        - archived IRC chat messages
emote_usages         - per-message emote occurrences (aggregated stats)
commands             - !commands seen in chat
chat_events          - bans/timeouts/subs/bits/raids
stream_tags          - many-to-many tags for a session
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Column,
    Integer,
    BigInteger,
    String,
    Text,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Table,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.database import Base


# ---------------------------------------------------------------------------
# Association table: session <-> tag
# ---------------------------------------------------------------------------
stream_tag_association = Table(
    "stream_tag_association",
    Base.metadata,
    Column("session_id", Integer, ForeignKey("stream_sessions.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", Integer, ForeignKey("stream_tags.id", ondelete="CASCADE"), primary_key=True),
)


# ---------------------------------------------------------------------------
# Streamers
# ---------------------------------------------------------------------------
class Streamer(Base):
    __tablename__ = "streamers"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # Twitch numeric id (from GraphQL)
    twitch_id = Column(String(32), unique=True, index=True, nullable=False)
    login = Column(String(64), unique=True, index=True, nullable=False)  # lowercase username
    display_name = Column(String(128), nullable=False)
    description = Column(Text, default="")
    profile_image_url = Column(Text, default="")
    offline_image_url = Column(Text, default="")  # banner
    broadcaster_type = Column(String(32), default="")  # partner | affiliate | ""
    is_live = Column(Boolean, default=False, index=True)
    current_game_id = Column(String(32), default="")
    current_game_name = Column(String(128), default="")
    current_stream_title = Column(Text, default="")
    current_viewers = Column(Integer, default=0)
    current_started_at = Column(DateTime, nullable=True)
    language = Column(String(16), default="")
    is_mature = Column(Boolean, default=False)
    # tracking settings
    is_tracked = Column(Boolean, default=True, index=True)
    is_paused = Column(Boolean, default=False)
    poll_interval = Column(Integer, default=60)  # seconds
    last_checked_at = Column(DateTime, nullable=True)
    last_live_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    sessions = relationship("StreamSession", back_populates="streamer", cascade="all, delete-orphan")
    messages = relationship("ChatMessage", back_populates="streamer", cascade="all, delete-orphan")
    events = relationship("ChatEvent", back_populates="streamer", cascade="all, delete-orphan")


# ---------------------------------------------------------------------------
# Stream sessions
# ---------------------------------------------------------------------------
class StreamSession(Base):
    __tablename__ = "stream_sessions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    streamer_id = Column(Integer, ForeignKey("streamers.id", ondelete="CASCADE"), index=True, nullable=False)
    twitch_stream_id = Column(String(32), index=True, nullable=True)
    started_at = Column(DateTime, index=True, nullable=False)
    ended_at = Column(DateTime, nullable=True)
    duration_seconds = Column(Integer, default=0)
    peak_viewers = Column(Integer, default=0)
    avg_viewers = Column(Float, default=0)
    median_viewers = Column(Float, default=0)
    game_id = Column(String(32), default="")
    game_name = Column(String(128), default="")
    title = Column(Text, default="")
    language = Column(String(16), default="")
    is_mature = Column(Boolean, default=False)

    streamer = relationship("Streamer", back_populates="sessions")
    snapshots = relationship("OnlineSnapshot", back_populates="session", cascade="all, delete-orphan")
    tags = relationship("StreamTag", secondary=stream_tag_association, back_populates="sessions")

    __table_args__ = (Index("ix_sessions_streamer_started", "streamer_id", "started_at"),)


class OnlineSnapshot(Base):
    __tablename__ = "online_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(Integer, ForeignKey("stream_sessions.id", ondelete="CASCADE"), index=True, nullable=False)
    streamer_id = Column(Integer, ForeignKey("streamers.id", ondelete="CASCADE"), index=True, nullable=False)
    timestamp = Column(DateTime, index=True, nullable=False, default=datetime.utcnow)
    viewers = Column(Integer, default=0)

    session = relationship("StreamSession", back_populates="snapshots")
    __table_args__ = (Index("ix_snap_streamer_ts", "streamer_id", "timestamp"),)


class StreamTag(Base):
    __tablename__ = "stream_tags"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(64), unique=True, index=True, nullable=False)
    sessions = relationship("StreamSession", secondary=stream_tag_association, back_populates="tags")


# ---------------------------------------------------------------------------
# Chat
# ---------------------------------------------------------------------------
class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    streamer_id = Column(Integer, ForeignKey("streamers.id", ondelete="CASCADE"), index=True, nullable=False)
    session_id = Column(Integer, ForeignKey("stream_sessions.id", ondelete="SET NULL"), index=True, nullable=True)
    twitch_msg_id = Column(String(64), index=True, nullable=True)
    user_id = Column(String(32), index=True, nullable=True)
    user_login = Column(String(64), index=True, nullable=False)
    user_display = Column(String(128), nullable=False)
    user_color = Column(String(16), default="")
    text = Column(Text, nullable=False)
    is_action = Column(Boolean, default=False)  # /me
    is_command = Column(Boolean, default=False, index=True)
    timestamp = Column(DateTime, index=True, nullable=False, default=datetime.utcnow)
    raw_tags = Column(Text, default="")  # JSON of IRC tags for debugging

    streamer = relationship("Streamer", back_populates="messages")
    emote_usages = relationship("EmoteUsage", back_populates="message", cascade="all, delete-orphan")

    __table_args__ = (Index("ix_msg_streamer_ts", "streamer_id", "timestamp"),)


class EmoteUsage(Base):
    __tablename__ = "emote_usages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    message_id = Column(Integer, ForeignKey("chat_messages.id", ondelete="CASCADE"), index=True, nullable=False)
    emote_id = Column(String(32), index=True, nullable=False)
    emote_name = Column(String(64), index=True, nullable=False)
    count = Column(Integer, default=1)

    message = relationship("ChatMessage", back_populates="emote_usages")


class Command(Base):
    __tablename__ = "commands"

    id = Column(Integer, primary_key=True, autoincrement=True)
    streamer_id = Column(Integer, ForeignKey("streamers.id", ondelete="CASCADE"), index=True, nullable=False)
    name = Column(String(64), index=True, nullable=False)  # e.g. "!discord"
    args = Column(Text, default="")
    user_login = Column(String(64), default="")
    timestamp = Column(DateTime, index=True, nullable=False, default=datetime.utcnow)


class ChatEvent(Base):
    __tablename__ = "chat_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    streamer_id = Column(Integer, ForeignKey("streamers.id", ondelete="CASCADE"), index=True, nullable=False)
    session_id = Column(Integer, ForeignKey("stream_sessions.id", ondelete="SET NULL"), index=True, nullable=True)
    event_type = Column(String(32), index=True, nullable=False)  # ban|timeout|sub|resub|bits|raid|host
    user_login = Column(String(64), default="")  # target / actor
    target_login = Column(String(64), default="")
    message = Column(Text, default="")
    amount = Column(Integer, default=0)  # bits / months / raid viewers
    reason = Column(Text, default="")
    timestamp = Column(DateTime, index=True, nullable=False, default=datetime.utcnow)

    streamer = relationship("Streamer", back_populates="events")

# ---------------------------------------------------------------------------
# Chat users (for bot detection & user tracking)
# ---------------------------------------------------------------------------
class ChatUser(Base):
    __tablename__ = 'chat_users'

    id = Column(Integer, primary_key=True, autoincrement=True)
    twitch_user_id = Column(String(32), unique=True, index=True, nullable=False)
    login = Column(String(64), index=True, nullable=False)
    display_name = Column(String(128), nullable=False)
    profile_image_url = Column(Text, default='')
    account_created_at = Column(DateTime, nullable=True)
    bio = Column(Text, default='')
    user_type = Column(String(32), default='')
    has_profile_image = Column(Boolean, default=True)
    # Bot detection
    is_bot = Column(Boolean, default=False, index=True)
    bot_score = Column(Integer, default=0)  # 0-100
    bot_reasons = Column(Text, default='')  # JSON array of reasons
    # Stats
    total_messages = Column(Integer, default=0)
    total_channels = Column(Integer, default=0)
    first_seen = Column(DateTime, nullable=True)
    last_seen = Column(DateTime, nullable=True)
    badges = Column(Text, default='')  # JSON of badges
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class UserActivity(Base):
    __tablename__ = 'user_activities'

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(32), index=True, nullable=False)
    streamer_id = Column(Integer, ForeignKey('streamers.id', ondelete='CASCADE'), index=True, nullable=False)
    login = Column(String(64), index=True, nullable=False)
    display_name = Column(String(128), nullable=False)
    message_count = Column(Integer, default=0)
    first_seen = Column(DateTime, nullable=True)
    last_seen = Column(DateTime, nullable=True)
    messages_per_minute = Column(Float, default=0)
    unique_messages = Column(Integer, default=0)
    duplicate_ratio = Column(Float, default=0)
    activity_hours = Column(Integer, default=0)
    is_bot = Column(Boolean, default=False, index=True)
    bot_score = Column(Integer, default=0)
    bot_reasons = Column(Text, default='')
    last_messages = Column(Text, default='')  # JSON array of recent messages
    user_color = Column(String(16), default='')
    has_color = Column(Boolean, default=False)
    badge_count = Column(Integer, default=0)
    is_subscriber = Column(Boolean, default=False)
    is_moderator = Column(Boolean, default=False)

    __table_args__ = (Index('ix_user_activity', 'user_id', 'streamer_id'),)


# ---------------------------------------------------------------------------
# Chat presence — silent lurkers seen in the chat userlist (IRC NAMES)
# ---------------------------------------------------------------------------
class ChatPresence(Base):
    __tablename__ = 'chat_presences'

    id = Column(Integer, primary_key=True, autoincrement=True)
    streamer_id = Column(Integer, ForeignKey('streamers.id', ondelete='CASCADE'), index=True, nullable=False)
    session_id = Column(Integer, ForeignKey('stream_sessions.id', ondelete='SET NULL'), index=True, nullable=True)
    login = Column(String(64), index=True, nullable=False)
    first_seen = Column(DateTime, index=True, nullable=False)
    last_seen = Column(DateTime, index=True, nullable=False)
    samples = Column(Integer, default=1)  # in how many NAMES snapshots seen

    __table_args__ = (
        Index('ix_presence_streamer_session_login', 'streamer_id', 'session_id', 'login', unique=True),
        Index('ix_presence_login_last', 'login', 'last_seen'),
    )


class ChurnEvent(Base):
    """Per-minute join/part churn of a channel's chat + NAMES snapshot size."""
    __tablename__ = 'churn_events'

    id = Column(Integer, primary_key=True, autoincrement=True)
    streamer_id = Column(Integer, ForeignKey('streamers.id', ondelete='CASCADE'), index=True, nullable=False)
    minute = Column(DateTime, index=True, nullable=False)  # truncated to minute
    joins = Column(Integer, default=0)
    parts = Column(Integer, default=0)
    snapshot_size = Column(Integer, nullable=True)  # nicks returned by last NAMES

    __table_args__ = (
        Index('ix_churn_streamer_minute', 'streamer_id', 'minute'),
        UniqueConstraint('streamer_id', 'minute', name='uq_churn_streamer_minute'),
        {'sqlite_autoincrement': True},
    )
