"""Pydantic schemas for API request/response models."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Streamer
# ---------------------------------------------------------------------------
class StreamerOut(BaseModel):
    id: int
    twitch_id: str
    login: str
    display_name: str
    description: str = ""
    profile_image_url: str = ""
    offline_image_url: str = ""
    broadcaster_type: str = ""
    is_live: bool = False
    current_game_id: str = ""
    current_game_name: str = ""
    current_stream_title: str = ""
    current_viewers: int = 0
    current_started_at: datetime | None = None
    language: str = ""
    is_mature: bool = False
    is_tracked: bool = True
    is_paused: bool = False
    poll_interval: int = 60
    last_checked_at: datetime | None = None
    last_live_at: datetime | None = None
    created_at: datetime | None = None

    class Config:
        from_attributes = True


class StreamerAdd(BaseModel):
    login: str = Field(..., description="Twitch username or twitch.tv/<name> URL")


class StreamerUpdate(BaseModel):
    is_paused: bool | None = None
    poll_interval: int | None = None
    is_tracked: bool | None = None


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------
class SearchResult(BaseModel):
    twitch_id: str
    login: str
    display_name: str
    avatar: str = ""
    followers: int = 0
    is_live: bool = False
    viewers: int = 0
    game: str = ""
    is_tracked: bool = False  # filled by API


# ---------------------------------------------------------------------------
# Sessions / snapshots
# ---------------------------------------------------------------------------
class SessionOut(BaseModel):
    id: int
    streamer_id: int
    twitch_stream_id: str | None = None
    started_at: datetime
    ended_at: datetime | None = None
    duration_seconds: int = 0
    peak_viewers: int = 0
    avg_viewers: float = 0
    median_viewers: float = 0
    game_id: str = ""
    game_name: str = ""
    title: str = ""
    language: str = ""
    is_mature: bool = False
    tags: list[str] = []

    class Config:
        from_attributes = True


class SnapshotOut(BaseModel):
    timestamp: datetime
    viewers: int

    class Config:
        from_attributes = True


# ---------------------------------------------------------------------------
# Chat
# ---------------------------------------------------------------------------
class ChatMessageOut(BaseModel):
    id: int
    streamer_id: int
    session_id: int | None = None
    user_login: str
    user_display: str
    user_color: str = ""
    text: str
    is_action: bool = False
    is_command: bool = False
    timestamp: datetime

    class Config:
        from_attributes = True


class ChatEventOut(BaseModel):
    id: int
    streamer_id: int
    event_type: str
    user_login: str = ""
    target_login: str = ""
    message: str = ""
    amount: int = 0
    reason: str = ""
    timestamp: datetime

    class Config:
        from_attributes = True


# ---------------------------------------------------------------------------
# Analytics
# ---------------------------------------------------------------------------
class CategoryStat(BaseModel):
    game: str
    count: int
    total_viewers: int = 0


class EmoteStat(BaseModel):
    emote_name: str
    count: int


class CommandStat(BaseModel):
    name: str
    count: int


class HeatmapCell(BaseModel):
    day_of_week: int  # 0=Mon
    hour: int
    count: int


class UserStat(BaseModel):
    user_login: str
    user_display: str
    message_count: int
    top_emotes: list[EmoteStat] = []


class ComparePoint(BaseModel):
    timestamp: datetime
    values: dict[str, int]  # login -> viewers


# ---------------------------------------------------------------------------
# Generic
# ---------------------------------------------------------------------------
class StatsOut(BaseModel):
    streamers: int
    live: int
    sessions: int
    messages: int
    events: int
    commands: int


class MessageOut(BaseModel):
    message: str