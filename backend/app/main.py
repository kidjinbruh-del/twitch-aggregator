"""FastAPI application — main entry point.

Serves the REST API, WebSocket endpoint, and (in production) the built frontend.
"""
from __future__ import annotations

import csv
import io
import json
import re
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import (
    Body,
    Depends,
    FastAPI,
    HTTPException,
    Query,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, case, text as sql_text, or_, exists
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import init_db, get_async_session
from app.logger import log
from app.models import (
    ChatEvent,
    ChatMessage,
    ChatPresence,
    ChatUser,
    ChurnEvent,
    Command,
    EmoteUsage,
    OnlineSnapshot,
    StreamSession,
    StreamTag,
    Streamer,
    UserActivity,
)
from app.parser_service import parser_service
from app.schemas import (
    CategoryStat,
    ChatEventOut,
    ChatMessageOut,
    CommandStat,
    EmoteStat,
    HeatmapCell,
    MessageOut,
    SessionOut,
    SnapshotOut,
    StatsOut,
    StreamerAdd,
    StreamerOut,
    StreamerUpdate,
    SearchResult,
    UserStat,
)
from app.twitch_client import twitch, TwitchError, parse_ts
from app.config import settings as _settings
from app.bot_detector import bot_detector
from app.chat_parser import _ENRICH_SEMAPHORE
from app.maintenance import maintenance
from app.history_import import import_recent_messages
from app.agents import llm as agent_llm
from app.agents import baseline as agent_baseline
from app.agents import chronobiology as agent_chrono
from app.agents import cadence as agent_cadence
from app.agents import farms as agent_farms
from app.agents import lexicon as agent_lexicon
from app.agents import dialogue as agent_dialogue
from app.agents.investigator import investigate
from app.agents.sentinel import sentinel
from app.obsidian_export import export_obsidian_archive, export_obsidian_streamer
from app.zonian_client import zonian
from app.ws_hub import hub

app = FastAPI(title="Twitch Aggregator", version="1.1.0")

# CORS for Vite dev server (same-origin in production, credentials not used)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# Observability: request metrics, audit trail, health probes
# ---------------------------------------------------------------------------
import threading as _threading
from pathlib import Path as _Path

_METRICS_LOCK = _threading.Lock()
_m_count: dict[tuple[str, str, int], int] = {}
_m_lat_sum: dict[str, float] = {}
_m_lat_count: dict[str, int] = {}
_m_lat_hist: dict[str, list[int]] = {}  # route -> cumulative per-bucket counts
_LAT_BUCKETS = [0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0]
_AUDIT_LOG = _Path(__file__).resolve().parent.parent / "data" / "audit.log"


def _norm_route(path: str) -> str:
    """Collapse numeric/uuid path segments so metrics cardinality stays bounded."""
    parts = [p for p in path.split("/") if p]
    out = []
    for p in parts[:4]:  # keep depth bounded
        out.append("{id}" if (p.isdigit() or len(p) >= 16 and "-" in p or len(p) == 32) else p)
    return "/" + "/".join(out)


@app.middleware("http")
async def observability_middleware(request: _Request, call_next):
    import time as _perf
    t0 = _perf.perf_counter()
    response = await call_next(request)
    dur = _perf.perf_counter() - t0

    route = _norm_route(request.url.path)
    status = response.status_code
    with _METRICS_LOCK:
        key = (request.method, route, status)
        _m_count[key] = _m_count.get(key, 0) + 1
        bucket = f"{route}|{request.method}"
        _m_lat_sum[bucket] = _m_lat_sum.get(bucket, 0.0) + dur
        _m_lat_count[bucket] = _m_lat_count.get(bucket, 0) + 1
        hist = _m_lat_hist.setdefault(bucket, [0] * len(_LAT_BUCKETS))
        for i, b in enumerate(_LAT_BUCKETS):
            if dur <= b:
                hist[i] += 1
                break
        else:
            hist[-1] += 0  # above last bucket: counted only in _count via le=+Inf below

    # audit every mutating API action (who did it — ip; what — method+path)
    if request.method in ("POST", "DELETE", "PATCH") and request.url.path.startswith("/api"):
        try:
            with open(_AUDIT_LOG, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({
                    "ts": datetime.utcnow().isoformat(),
                    "ip": request.client.host if request.client else "?",
                    "method": request.method,
                    "path": request.url.path,
                    "status": status,
                    "ms": round(dur * 1000),
                }, ensure_ascii=False) + "\n")
        except OSError:
            pass

    # slow-request log (>500ms) for the p95 work
    if dur > 0.5 and not request.url.path.startswith("/metrics"):
        log.warning("SLOW %s %s -> %s in %.0fms", request.method, request.url.path, status, dur * 1000)

    return response


@app.get("/metrics")
async def prometheus_metrics():
    """Prometheus text exposition — no third-party dependency needed."""
    lines = []
    with _METRICS_LOCK:
        lines.append("# HELP http_requests_total Total HTTP requests.")
        lines.append("# TYPE http_requests_total counter")
        for (method, route, status), n in sorted(_m_count.items()):
            lines.append(f'http_requests_total{{method="{method}",route="{route}",code="{status}"}} {n}')

        lines.append("# HELP http_request_duration_seconds Cumulative latency histogram.")
        lines.append("# TYPE http_request_duration_seconds histogram")
        for bucket, hist in _m_lat_hist.items():
            route, method = bucket.split("|", 1)
            total = sum(hist)
            for i, b in enumerate(_LAT_BUCKETS):
                lines.append(
                    f'http_request_duration_seconds_bucket{{method="{method}",route="{route}",le="{b}"}} {hist[i]}'
                )
            lines.append(f'http_request_duration_seconds_bucket{{method="{method}",route="{route}",le="+Inf"}} {total}')
            s = _m_lat_sum.get(bucket, 0.0)
            lines.append(f'http_request_duration_seconds_sum{{method="{method}",route="{route}"}} {s:.6f}')
            lines.append(f'http_request_duration_seconds_count{{method="{method}",route="{route}"}} {total}')
    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")


@app.get("/healthz")
async def healthz():
    """Liveness: process is up."""
    return {"status": "ok"}


@app.get("/readyz")
async def readyz(db: AsyncSession = Depends(get_async_session)):
    """Readiness: DB answers — safe to receive traffic."""
    try:
        await db.execute(select(1))
        return {"status": "ready"}
    except Exception:
        raise HTTPException(503, "database not ready")


# ---------------------------------------------------------------------------
# Public-access protection: lightweight per-IP rate limiting
# ---------------------------------------------------------------------------
import time as _time
from collections import defaultdict as _defaultdict, deque as _deque

from fastapi.requests import Request as _Request
from fastapi.responses import JSONResponse as _JSONResponse

_RATE_RULES: list[tuple[str, tuple[int, int]]] = [
    # (path prefix, (max requests, window seconds))
    # Calibrated for real SPA behaviour: every page polls its endpoints
    # every 10-30 s, and users open several tabs.
    ("/api/users/enrich", (20, 60)),
    ("/api/search", (40, 60)),
    ("/api/export", (5, 300)),
    ("/api/analytics/audience-overlap", (12, 60)),
    ("/api/analytics/bot-detection-report", (10, 60)),
    ("/api/streamers", (180, 60)),         # GETs; POSTs get the tighter rule below
]
_RATE_DEFAULT = (500, 60)
_buckets: dict[str, dict[str, _deque]] = _defaultdict(lambda: _defaultdict(_deque))


@app.middleware("http")
async def rate_limit_middleware(request: _Request, call_next):
    path = request.url.path
    if path.startswith("/api"):
        ip = request.client.host if request.client else "?"
        # pick the longest matching prefix rule
        rule = None
        for prefix, r in _RATE_RULES:
            if path.startswith(prefix) and (rule is None or len(prefix) > len(rule[0])):
                rule = (prefix, r)
        limit, window = rule[1] if rule else _RATE_DEFAULT
        # writes are expensive: adding channels triggers IRC joins & polling
        if request.method in ("POST", "DELETE") and path.startswith("/api/streamers"):
            limit, window = (8, 3600)
        key = f"{ip}:{rule[0] if rule else 'default'}:{request.method if request.method != 'GET' else 'any'}"
        dq = _buckets[key][f"{limit}/{window}"]
        now = _time.monotonic()
        while dq and dq[0] < now - window:
            dq.popleft()
        if len(dq) >= limit:
            return _JSONResponse(
                {"detail": "Слишком много запросов. Подождите немного и попробуйте снова."},
                status_code=429,
            )
        dq.append(now)
        # opportunistic cleanup so idle buckets don't grow unbounded
        if len(_buckets) > 5000:
            stale = [k for k, v in _buckets.items()
                     if all(len(d) == 0 or d[-1] < now - 3600 for d in v.values())]
            for k in stale[:2000]:
                _buckets.pop(k, None)
    return await call_next(request)

# Frontend build directory (served in production)
FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    await parser_service.start()
    await maintenance.start()
    await sentinel.start()
    log.info("Application started")
    yield
    await sentinel.stop()
    await maintenance.stop()
    await parser_service.stop()
    await zonian.close()
    await agent_llm.aclose()
    log.info("Application stopped")


app.router.lifespan_context = lifespan


# ---------------------------------------------------------------------------
# WebSocket
# ---------------------------------------------------------------------------
@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    await hub.connect(ws)
    try:
        while True:
            # we don't expect client messages, but keep the loop alive
            await ws.receive_text()
    except WebSocketDisconnect:
        await hub.disconnect(ws)


# ---------------------------------------------------------------------------
# Streamers CRUD
# ---------------------------------------------------------------------------
@app.get("/api/streamers", response_model=list[StreamerOut])
async def list_streamers(db: AsyncSession = Depends(get_async_session)):
    res = await db.execute(select(Streamer).order_by(Streamer.display_name))
    return res.scalars().all()


@app.get("/api/streamers/{streamer_id}", response_model=StreamerOut)
async def get_streamer(streamer_id: int, db: AsyncSession = Depends(get_async_session)):
    s = await db.get(Streamer, streamer_id)
    if not s:
        raise HTTPException(404, "Streamer not found")
    return s


@app.post("/api/streamers", response_model=StreamerOut)
async def add_streamer(body: StreamerAdd, db: AsyncSession = Depends(get_async_session)):
    # accept either "name" or "https://twitch.tv/name"
    login = body.login.strip()
    m = re.search(r"twitch\.tv/([^/?#\s]+)", login)
    if m:
        login = m.group(1)
    login = login.lower().lstrip("@")
    if not login:
        raise HTTPException(400, "Invalid login")

    # check if already tracked
    res = await db.execute(select(Streamer).where(Streamer.login == login))
    existing = res.scalars().first()
    if existing:
        return existing

    # resource guard for the public deployment
    total_res = await db.execute(select(func.count(Streamer.id)).where(Streamer.is_tracked.is_(True)))
    if (total_res.scalar() or 0) >= _settings.max_streamers:
        raise HTTPException(
            403,
            f"Достигнут лимит отслеживаемых каналов ({settings.max_streamers}). Попробуйте позже.",
        )

    # validate via Twitch
    try:
        info = await twitch.get_channel(login)
    except TwitchError as exc:
        raise HTTPException(502, f"Twitch error: {exc}")
    if not info or not info.get("twitch_id"):
        raise HTTPException(404, f"Streamer '{login}' not found on Twitch")

    s = Streamer(
        twitch_id=info["twitch_id"],
        login=info["login"],
        display_name=info["display_name"],
        description=info.get("description", ""),
        profile_image_url=info.get("profile_image_url", ""),
        offline_image_url=info.get("offline_image_url", ""),
        broadcaster_type=info.get("broadcaster_type", ""),
        is_live=info.get("is_live", False),
        current_game_name=info.get("game_name", ""),
        current_stream_title=info.get("title", ""),
        current_viewers=info.get("viewers", 0),
        current_started_at=_parse_ts(info.get("started_at")),
        language=info.get("language", ""),
        is_mature=info.get("is_mature", False),
        is_tracked=True,
        poll_interval=60,
    )
    db.add(s)
    await db.commit()
    await db.refresh(s)
    # trigger an immediate poll
    await parser_service.poll_now(s.id)
    return s


@app.patch("/api/streamers/{streamer_id}", response_model=StreamerOut)
async def update_streamer(
    streamer_id: int, body: StreamerUpdate, db: AsyncSession = Depends(get_async_session)
):
    s = await db.get(Streamer, streamer_id)
    if not s:
        raise HTTPException(404, "Streamer not found")
    if body.is_paused is not None:
        s.is_paused = body.is_paused
    if body.poll_interval is not None:
        # clamp to a sane range: 15s .. 1h (protects against API hammering)
        s.poll_interval = max(15, min(3600, int(body.poll_interval)))
    if body.is_tracked is not None:
        s.is_tracked = body.is_tracked
    await db.commit()
    await db.refresh(s)
    return s


@app.delete("/api/streamers/{streamer_id}", response_model=MessageOut)
async def delete_streamer(streamer_id: int, db: AsyncSession = Depends(get_async_session)):
    s = await db.get(Streamer, streamer_id)
    if not s:
        raise HTTPException(404, "Streamer not found")
    login = s.login
    # Remove from the poll schedule
    parser_service.forget(streamer_id)
    await db.delete(s)
    await db.commit()
    # Stop chat listener for this channel
    from app.chat_parser import chat_parser

    await chat_parser.leave(login)
    return MessageOut(message=f"Removed {login}")


@app.post("/api/streamers/{streamer_id}/poll", response_model=MessageOut)
async def poll_streamer(streamer_id: int, db: AsyncSession = Depends(get_async_session)):
    s = await db.get(Streamer, streamer_id)
    if not s:
        raise HTTPException(404, "Streamer not found")
    await parser_service.poll_now(s.id)
    return MessageOut(message="Poll triggered")


# ---------------------------------------------------------------------------
# Search (global, across ALL Twitch)
# ---------------------------------------------------------------------------
@app.get("/api/search", response_model=list[SearchResult])
async def search(
    q: str = Query(..., min_length=1, description="Search query"),
    db: AsyncSession = Depends(get_async_session),
):
    try:
        results = await twitch.search_channels(q, limit=10)
    except TwitchError as exc:
        raise HTTPException(502, f"Twitch search error: {exc}")
    # mark which are already tracked
    if results:
        logins = [r["login"] for r in results]
        res = await db.execute(select(Streamer.login).where(Streamer.login.in_(logins)))
        tracked = {r[0] for r in res.all()}
        for r in results:
            r["is_tracked"] = r["login"] in tracked
    return results


# ---------------------------------------------------------------------------
# Sessions & snapshots
# ---------------------------------------------------------------------------
@app.get("/api/streamers/{streamer_id}/sessions", response_model=list[SessionOut])
async def list_sessions(
    streamer_id: int,
    limit: int = Query(50, le=200),
    db: AsyncSession = Depends(get_async_session),
):
    res = await db.execute(
        select(StreamSession)
        .where(StreamSession.streamer_id == streamer_id)
        .options(selectinload(StreamSession.tags))
        .order_by(StreamSession.started_at.desc())
        .limit(limit)
    )
    sessions = res.scalars().all()
    out = []
    for s in sessions:
        d = SessionOut.model_validate(s)
        d.tags = [t.name for t in s.tags]
        out.append(d)
    return out


@app.get("/api/streamers/{streamer_id}/online", response_model=list[SnapshotOut])
async def get_online_history(
    streamer_id: int,
    period: str = Query("24h", pattern="^(24h|7d|30d)$"),
    db: AsyncSession = Depends(get_async_session),
):
    now = datetime.utcnow()
    delta = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30)}[period]
    since = now - delta

    # Bucket size grows with the window so the chart stays light and readable:
    # 24h -> 5 min, 7d -> 60 min, 30d -> 6 h per point.
    bucket_minutes = {"24h": 5, "7d": 60, "30d": 360}[period]

    # Average viewers within each time bucket (SQLite epoch math)
    res = await db.execute(
        select(
            func.min(OnlineSnapshot.timestamp).label("ts"),
            func.avg(OnlineSnapshot.viewers).label("v"),
        )
        .where(
            OnlineSnapshot.streamer_id == streamer_id,
            OnlineSnapshot.timestamp >= since,
        )
        .group_by(
            (func.strftime("%s", OnlineSnapshot.timestamp) / (bucket_minutes * 60))
        )
        .order_by("ts")
    )
    return [SnapshotOut(timestamp=r[0], viewers=round(r[1] or 0)) for r in res.all()]


@app.get("/api/streamers/{streamer_id}/stats")
async def get_streamer_stats(
    streamer_id: int,
    period: str = Query("30d", pattern="^(24h|7d|30d)$"),
    db: AsyncSession = Depends(get_async_session),
):
    now = datetime.utcnow()
    delta = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30)}[period]
    since = now - delta

    # sessions in period
    res = await db.execute(
        select(StreamSession).where(
            StreamSession.streamer_id == streamer_id, StreamSession.started_at >= since
        )
    )
    sessions = res.scalars().all()
    peaks = [s.peak_viewers for s in sessions if s.peak_viewers]
    durations = [s.duration_seconds for s in sessions if s.duration_seconds]

    # category breakdown
    cat_res = await db.execute(
        select(StreamSession.game_name, func.count(), func.sum(StreamSession.peak_viewers))
        .where(StreamSession.streamer_id == streamer_id, StreamSession.started_at >= since)
        .group_by(StreamSession.game_name)
        .order_by(func.count().desc())
    )
    categories = [
        {"game": r[0] or "Unknown", "count": r[1], "total_viewers": r[2] or 0} for r in cat_res.all()
    ]

    # peak by day
    day_res = await db.execute(
        select(
            func.date(StreamSession.started_at).label("d"),
            func.max(StreamSession.peak_viewers).label("peak"),
        )
        .where(StreamSession.streamer_id == streamer_id, StreamSession.started_at >= since)
        .group_by("d")
        .order_by("d")
    )
    peaks_by_day = [{"date": str(r[0]), "peak": r[1] or 0} for r in day_res.all()]

    return {
        "period": period,
        "sessions": len(sessions),
        "avg_peak": sum(peaks) / len(peaks) if peaks else 0,
        "max_peak": max(peaks) if peaks else 0,
        "median_peak": sorted(peaks)[len(peaks) // 2] if peaks else 0,
        "avg_duration": sum(durations) / len(durations) if durations else 0,
        "total_duration": sum(durations),
        "categories": categories,
        "peaks_by_day": peaks_by_day,
    }


# ---------------------------------------------------------------------------
# Chat archive
# ---------------------------------------------------------------------------
@app.get("/api/streamers/{streamer_id}/chat", response_model=list[ChatMessageOut])
async def get_chat(
    streamer_id: int,
    limit: int = Query(100, le=1000),
    offset: int = Query(0, ge=0),
    search: str | None = Query(None),
    user: str | None = Query(None),
    command_only: bool = Query(False),
    db: AsyncSession = Depends(get_async_session),
):
    stmt = select(ChatMessage).where(ChatMessage.streamer_id == streamer_id)
    if search:
        stmt = stmt.where(ChatMessage.text.ilike(f"%{search}%"))
    if user:
        stmt = stmt.where(ChatMessage.user_login.ilike(f"%{user}%"))
    if command_only:
        stmt = stmt.where(ChatMessage.is_command.is_(True))
    stmt = stmt.order_by(ChatMessage.timestamp.desc()).limit(limit).offset(offset)
    res = await db.execute(stmt)
    return res.scalars().all()


@app.get("/api/streamers/{streamer_id}/events", response_model=list[ChatEventOut])
async def get_events(
    streamer_id: int,
    limit: int = Query(100, le=500),
    db: AsyncSession = Depends(get_async_session),
):
    res = await db.execute(
        select(ChatEvent)
        .where(ChatEvent.streamer_id == streamer_id)
        .order_by(ChatEvent.timestamp.desc())
        .limit(limit)
    )
    return res.scalars().all()


@app.get("/api/chat/search", response_model=list[ChatMessageOut])
async def search_chat_global(
    q: str = Query(..., min_length=1),
    streamer_id: int | None = Query(None),
    user: str | None = Query(None),
    limit: int = Query(50, le=200),
    db: AsyncSession = Depends(get_async_session),
):
    stmt = select(ChatMessage).where(ChatMessage.text.ilike(f"%{q}%"))
    if streamer_id:
        stmt = stmt.where(ChatMessage.streamer_id == streamer_id)
    if user:
        stmt = stmt.where(ChatMessage.user_login.ilike(f"%{user}%"))
    stmt = stmt.order_by(ChatMessage.timestamp.desc()).limit(limit)
    res = await db.execute(stmt)
    return res.scalars().all()


@app.get("/api/streamers/{streamer_id}/user-stats", response_model=list[UserStat])
async def user_stats(
    streamer_id: int,
    limit: int = Query(20, le=100),
    db: AsyncSession = Depends(get_async_session),
):
    # top chatters
    res = await db.execute(
        select(ChatMessage.user_login, ChatMessage.user_display, func.count(ChatMessage.id))
        .where(ChatMessage.streamer_id == streamer_id)
        .group_by(ChatMessage.user_login, ChatMessage.user_display)
        .order_by(func.count(ChatMessage.id).desc())
        .limit(limit)
    )
    rows = res.all()
    out = []
    for user_login, user_display, count in rows:
        # top emotes for this user
        em_res = await db.execute(
            select(EmoteUsage.emote_name, func.sum(EmoteUsage.count))
            .join(ChatMessage, ChatMessage.id == EmoteUsage.message_id)
            .where(ChatMessage.streamer_id == streamer_id, ChatMessage.user_login == user_login)
            .group_by(EmoteUsage.emote_name)
            .order_by(func.sum(EmoteUsage.count).desc())
            .limit(5)
        )
        top_emotes = [EmoteStat(emote_name=r[0], count=r[1] or 0) for r in em_res.all()]
        out.append(UserStat(user_login=user_login, user_display=user_display, message_count=count, top_emotes=top_emotes))
    return out


@app.get("/api/streamers/{streamer_id}/chat-stats")
async def get_chat_stats(
    streamer_id: int,
    hours: int = Query(3, ge=1, le=72, description="Analysis window in hours"),
    db: AsyncSession = Depends(get_async_session),
):
    """Chat activity analytics: messages/min timeline, who writes (with bot
    scores), what they write (top words/phrases), emote usage."""
    since = datetime.utcnow() - timedelta(hours=hours)

    # --- messages-per-minute timeline (bucketed to keep payloads small) ---
    bucket_seconds = 60 if hours <= 6 else 300 if hours <= 24 else 900
    res = await db.execute(
        select(
            func.min(ChatMessage.timestamp).label("ts"),
            func.count(ChatMessage.id).label("cnt"),
        )
        .where(ChatMessage.streamer_id == streamer_id, ChatMessage.timestamp >= since)
        .group_by(func.strftime("%s", ChatMessage.timestamp) / bucket_seconds)
        .order_by("ts")
    )
    timeline = [{"timestamp": r[0].isoformat(), "count": r[1]} for r in res.all()]

    # --- totals ---
    res = await db.execute(
        select(
            func.count(ChatMessage.id),
            func.count(func.distinct(ChatMessage.user_id)),
        ).where(ChatMessage.streamer_id == streamer_id, ChatMessage.timestamp >= since)
    )
    total_messages, unique_chatters = res.first() or (0, 0)
    mpm = round(total_messages / max(hours * 60, 1), 2)

    # --- top chatters joined with bot scores ---
    res = await db.execute(
        select(
            UserActivity.user_id,
            UserActivity.login,
            UserActivity.display_name,
            UserActivity.message_count,
            UserActivity.bot_score,
            UserActivity.is_bot,
            UserActivity.user_color,
            UserActivity.last_seen,
        )
        .where(UserActivity.streamer_id == streamer_id)
        .order_by(UserActivity.message_count.desc())
        .limit(15)
    )
    chatters = [
        {
            "user_id": r[0],
            "login": r[1],
            "display_name": r[2],
            "message_count": r[3],
            "bot_score": r[4],
            "is_bot": r[5],
            "user_color": r[6] or "",
            "last_seen": r[7].isoformat() if r[7] else None,
        }
        for r in res.all()
    ]

    # --- bot share among active users ---
    res = await db.execute(
        select(func.avg(UserActivity.bot_score)).where(UserActivity.streamer_id == streamer_id)
    )
    avg_bot_score = round(res.scalar() or 0, 1)

    # --- what they write: top words (len>=4, not pure numbers) ---
    res = await db.execute(
        select(ChatMessage.text)
        .where(ChatMessage.streamer_id == streamer_id, ChatMessage.timestamp >= since)
        .order_by(ChatMessage.timestamp.desc())
        .limit(2000)
    )
    stop_words = {
        "это", "что", "как", "не", "на", "по", "но", "а", "и", "в", "во",
        "the", "and", "for", "you", "this", "that", "with", "was", "are", "из",
    }
    word_freq: dict[str, int] = {}
    for (text,) in res.all():
        if not text:
            continue
        seen_in_msg: set[str] = set()
        for w in re.findall(r"[a-zA-Zа-яА-ЯёЁ]{4,}", text.lower()):
            if w in stop_words or w in seen_in_msg:
                continue
            seen_in_msg.add(w)
            word_freq[w] = word_freq.get(w, 0) + 1
    top_words = sorted(word_freq.items(), key=lambda kv: kv[1], reverse=True)[:20]

    return {
        "streamer_id": streamer_id,
        "window_hours": hours,
        "total_messages": total_messages,
        "unique_chatters": unique_chatters,
        "messages_per_minute": mpm,
        "avg_bot_score": avg_bot_score,
        "timeline": timeline,
        "top_chatters": chatters,
        "top_words": [{"word": w, "count": c} for w, c in top_words],
    }


# ---------------------------------------------------------------------------
# Analytics
# ---------------------------------------------------------------------------
@app.get("/api/analytics/overview", response_model=StatsOut)
async def analytics_overview(db: AsyncSession = Depends(get_async_session)):
    streamers = (await db.execute(select(func.count(Streamer.id)))).scalar() or 0
    live = (await db.execute(select(func.count(Streamer.id)).where(Streamer.is_live.is_(True)))).scalar() or 0
    sessions = (await db.execute(select(func.count(StreamSession.id)))).scalar() or 0
    messages = (await db.execute(select(func.count(ChatMessage.id)))).scalar() or 0
    events = (await db.execute(select(func.count(ChatEvent.id)))).scalar() or 0
    commands = (await db.execute(select(func.count(Command.id)))).scalar() or 0
    return StatsOut(
        streamers=streamers, live=live, sessions=sessions, messages=messages, events=events, commands=commands
    )


@app.get("/api/analytics/categories", response_model=list[CategoryStat])
async def analytics_categories(db: AsyncSession = Depends(get_async_session)):
    res = await db.execute(
        select(StreamSession.game_name, func.count(), func.sum(StreamSession.peak_viewers))
        .where(StreamSession.game_name != "")
        .group_by(StreamSession.game_name)
        .order_by(func.count().desc())
        .limit(20)
    )
    return [CategoryStat(game=r[0] or "Unknown", count=r[1], total_viewers=r[2] or 0) for r in res.all()]


@app.get("/api/analytics/emotes", response_model=list[EmoteStat])
async def analytics_emotes(
    streamer_id: int | None = Query(None),
    limit: int = Query(20, le=100),
    db: AsyncSession = Depends(get_async_session),
):
    stmt = (
        select(EmoteUsage.emote_name, func.sum(EmoteUsage.count))
        .join(ChatMessage, ChatMessage.id == EmoteUsage.message_id)
        .where(EmoteUsage.emote_name != "")
    )
    if streamer_id:
        stmt = stmt.where(ChatMessage.streamer_id == streamer_id)
    stmt = stmt.group_by(EmoteUsage.emote_name).order_by(func.sum(EmoteUsage.count).desc()).limit(limit)
    res = await db.execute(stmt)
    return [EmoteStat(emote_name=r[0], count=r[1] or 0) for r in res.all()]


@app.get("/api/analytics/commands", response_model=list[CommandStat])
async def analytics_commands(
    streamer_id: int | None = Query(None),
    limit: int = Query(20, le=100),
    db: AsyncSession = Depends(get_async_session),
):
    stmt = select(Command.name, func.count(Command.id))
    if streamer_id:
        stmt = stmt.where(Command.streamer_id == streamer_id)
    stmt = stmt.group_by(Command.name).order_by(func.count(Command.id).desc()).limit(limit)
    res = await db.execute(stmt)
    return [CommandStat(name=r[0], count=r[1]) for r in res.all()]


@app.get("/api/analytics/heatmap", response_model=list[HeatmapCell])
async def analytics_heatmap(
    streamer_id: int | None = Query(None),
    db: AsyncSession = Depends(get_async_session),
):
    """Activity heatmap: day-of-week × hour, based on chat messages."""
    # SQLite: strftime('%w', timestamp) -> 0=Sun..6=Sat ; we convert to Mon=0
    #         strftime('%H', timestamp) -> 00..23
    stmt = select(
        func.strftime("%w", ChatMessage.timestamp).label("dow"),
        func.strftime("%H", ChatMessage.timestamp).label("hr"),
        func.count(ChatMessage.id).label("cnt"),
    )
    if streamer_id:
        stmt = stmt.where(ChatMessage.streamer_id == streamer_id)
    stmt = stmt.group_by("dow", "hr")
    res = await db.execute(stmt)
    cells = []
    for r in res.all():
        dow_sun = int(r[0])
        dow_mon = (dow_sun - 1) % 7  # convert Sun=0 -> Mon=0 basis
        cells.append(HeatmapCell(day_of_week=dow_mon, hour=int(r[1]), count=r[2]))
    return cells


@app.get("/api/analytics/compare")
async def analytics_compare(
    ids: str = Query(..., description="Comma-separated streamer ids"),
    period: str = Query("24h", pattern="^(24h|7d|30d)$"),
    db: AsyncSession = Depends(get_async_session),
):
    id_list = [int(x) for x in ids.split(",") if x.strip()][:3]
    if not id_list:
        raise HTTPException(400, "Provide at least one streamer id")
    now = datetime.utcnow()
    delta = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30)}[period]
    since = now - delta
    bucket_minutes = {"24h": 5, "7d": 60, "30d": 360}[period]

    res = await db.execute(select(Streamer).where(Streamer.id.in_(id_list)))
    streamers = {s.id: s for s in res.scalars().all()}

    series: dict[int, list[dict]] = {sid: [] for sid in id_list}
    for sid in id_list:
        r = await db.execute(
            select(
                func.min(OnlineSnapshot.timestamp).label("ts"),
                func.avg(OnlineSnapshot.viewers).label("v"),
            )
            .where(OnlineSnapshot.streamer_id == sid, OnlineSnapshot.timestamp >= since)
            .group_by(func.strftime("%s", OnlineSnapshot.timestamp) / (bucket_minutes * 60))
            .order_by("ts")
        )
        series[sid] = [{"timestamp": row[0].isoformat(), "viewers": round(row[1] or 0)} for row in r.all()]

    return {
        "period": period,
        "streamers": [
            {"id": sid, "login": streamers[sid].login, "display_name": streamers[sid].display_name}
            for sid in id_list
            if sid in streamers
        ],
        "series": {str(sid): series[sid] for sid in id_list},
    }


@app.get("/api/analytics/top-streams")
async def top_streams_by_peak(db: AsyncSession = Depends(get_async_session)):
    res = await db.execute(
        select(
            StreamSession.id,
            StreamSession.streamer_id,
            Streamer.login,
            Streamer.display_name,
            StreamSession.peak_viewers,
            StreamSession.game_name,
            StreamSession.started_at,
            StreamSession.duration_seconds,
        )
        .join(Streamer, Streamer.id == StreamSession.streamer_id)
        .order_by(StreamSession.peak_viewers.desc())
        .limit(10)
    )
    return [
        {
            "session_id": r[0],
            "streamer_id": r[1],
            "login": r[2],
            "display_name": r[3],
            "peak_viewers": r[4],
            "game": r[5],
            "started_at": r[6].isoformat() if r[6] else None,
            "duration_seconds": r[7],
        }
        for r in res.all()
    ]



# ---------------------------------------------------------------------------
# Users & Bot Detection
# ---------------------------------------------------------------------------
@app.get("/api/users")
async def list_users(
    bot_only: bool = Query(False),
    limit: int = Query(100, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_async_session),
):
    """List all tracked chat users with bot scores."""
    stmt = select(ChatUser)
    if bot_only:
        stmt = stmt.where(ChatUser.is_bot.is_(True))
    stmt = stmt.order_by(ChatUser.bot_score.desc(), ChatUser.total_messages.desc()).limit(limit).offset(offset)
    res = await db.execute(stmt)
    users = res.scalars().all()
    return [
        {
            "twitch_user_id": u.twitch_user_id,
            "login": u.login,
            "display_name": u.display_name,
            "profile_image_url": u.profile_image_url,
            "is_bot": u.is_bot,
            "bot_score": u.bot_score,
            "bot_reasons": u.bot_reasons,
            "total_messages": u.total_messages,
            "total_channels": u.total_channels,
            "first_seen": u.first_seen.isoformat() if u.first_seen else None,
            "last_seen": u.last_seen.isoformat() if u.last_seen else None,
            "account_created_at": u.account_created_at.isoformat() if u.account_created_at else None,
        }
        for u in users
    ]


@app.get("/api/users/{user_id}")
async def get_user(
    user_id: str,
    db: AsyncSession = Depends(get_async_session),
):
    """Get detailed user info + bot analysis."""
    res = await db.execute(select(ChatUser).where(ChatUser.twitch_user_id == user_id))
    user = res.scalars().first()
    if not user:
        raise HTTPException(404, "User not found")

    # Get per-streamer activity
    res = await db.execute(
        select(UserActivity, Streamer.login, Streamer.display_name)
        .join(Streamer, Streamer.id == UserActivity.streamer_id)
        .where(UserActivity.user_id == user_id)
        .order_by(UserActivity.message_count.desc())
    )
    activities = []
    for act, s_login, s_display in res.all():
        activities.append({
            "streamer_login": s_login,
            "streamer_display_name": s_display,
            "message_count": act.message_count,
            "first_seen": act.first_seen.isoformat() if act.first_seen else None,
            "last_seen": act.last_seen.isoformat() if act.last_seen else None,
            "is_bot": act.is_bot,
            "bot_score": act.bot_score,
            "bot_reasons": act.bot_reasons,
            "is_subscriber": act.is_subscriber,
            "is_moderator": act.is_moderator,
            "badge_count": act.badge_count,
            "has_color": act.has_color,
            "last_messages": act.last_messages,
        })

    # Get recent messages across all channels
    res = await db.execute(
        select(ChatMessage, Streamer.login)
        .join(Streamer, Streamer.id == ChatMessage.streamer_id)
        .where(ChatMessage.user_id == user_id)
        .order_by(ChatMessage.timestamp.desc())
        .limit(50)
    )
    recent_messages = []
    for msg, s_login in res.all():
        recent_messages.append({
            "id": msg.id,
            "streamer_login": s_login,
            "text": msg.text,
            "timestamp": msg.timestamp.isoformat() if msg.timestamp else None,
            "is_command": msg.is_command,
            "is_action": msg.is_action,
        })

    return {
        "twitch_user_id": user.twitch_user_id,
        "login": user.login,
        "display_name": user.display_name,
        "profile_image_url": user.profile_image_url,
        "account_created_at": user.account_created_at.isoformat() if user.account_created_at else None,
        "bio": user.bio,
        "user_type": user.user_type,
        "is_bot": user.is_bot,
        "bot_score": user.bot_score,
        "bot_reasons": user.bot_reasons,
        "total_messages": user.total_messages,
        "total_channels": user.total_channels,
        "first_seen": user.first_seen.isoformat() if user.first_seen else None,
        "last_seen": user.last_seen.isoformat() if user.last_seen else None,
        "badges": user.badges,
        "activities": activities,
        "recent_messages": recent_messages,
    }


@app.get("/api/users/{user_id}/messages")
async def get_user_messages(
    user_id: str,
    limit: int = Query(100, le=1000),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_async_session),
):
    """Get all messages from a specific user across all streamers."""
    res = await db.execute(
        select(ChatMessage, Streamer.login, Streamer.display_name)
        .join(Streamer, Streamer.id == ChatMessage.streamer_id)
        .where(ChatMessage.user_id == user_id)
        .order_by(ChatMessage.timestamp.desc())
        .limit(limit)
        .offset(offset)
    )
    return [
        {
            "id": m.id,
            "streamer_login": s_login,
            "streamer_display_name": s_display,
            "text": m.text,
            "timestamp": m.timestamp.isoformat() if m.timestamp else None,
            "is_command": m.is_command,
            "is_action": m.is_action,
            "user_color": m.user_color,
        }
        for m, s_login, s_display in res.all()
    ]


@app.get("/api/streamers/{streamer_id}/users")
async def get_streamer_users(
    streamer_id: int,
    bot_only: bool = Query(False),
    limit: int = Query(100, le=500),
    db: AsyncSession = Depends(get_async_session),
):
    """Get all users in a streamer's chat with bot scores."""
    stmt = (
        select(UserActivity)
        .where(UserActivity.streamer_id == streamer_id)
    )
    if bot_only:
        stmt = stmt.where(UserActivity.is_bot.is_(True))
    stmt = stmt.order_by(UserActivity.bot_score.desc(), UserActivity.message_count.desc()).limit(limit)
    res = await db.execute(stmt)
    return [
        {
            "user_id": a.user_id,
            "login": a.login,
            "display_name": a.display_name,
            "message_count": a.message_count,
            "is_bot": a.is_bot,
            "bot_score": a.bot_score,
            "bot_reasons": a.bot_reasons,
            "first_seen": a.first_seen.isoformat() if a.first_seen else None,
            "last_seen": a.last_seen.isoformat() if a.last_seen else None,
            "is_subscriber": a.is_subscriber,
            "is_moderator": a.is_moderator,
            "badge_count": a.badge_count,
            "has_color": a.has_color,
            "user_color": a.user_color,
            "last_messages": a.last_messages,
        }
        for a in res.scalars().all()
    ]


@app.get("/api/streamers/{streamer_id}/bots")
async def get_streamer_bots(
    streamer_id: int,
    db: AsyncSession = Depends(get_async_session),
):
    """Get bot analysis summary for a streamer's chat."""
    # Total users
    total_res = await db.execute(
        select(func.count(UserActivity.id)).where(UserActivity.streamer_id == streamer_id)
    )
    total_users = total_res.scalar() or 0

    # Bot users
    bot_res = await db.execute(
        select(func.count(UserActivity.id)).where(
            UserActivity.streamer_id == streamer_id,
            UserActivity.is_bot.is_(True),
        )
    )
    bot_count = bot_res.scalar() or 0

    # Suspicious users
    susp_res = await db.execute(
        select(func.count(UserActivity.id)).where(
            UserActivity.streamer_id == streamer_id,
            UserActivity.bot_score >= 30,
            UserActivity.bot_score < 50,
        )
    )
    suspicious_count = susp_res.scalar() or 0

    # Top bots
    top_bots_res = await db.execute(
        select(UserActivity)
        .where(UserActivity.streamer_id == streamer_id, UserActivity.bot_score > 0)
        .order_by(UserActivity.bot_score.desc())
        .limit(20)
    )
    top_bots = [
        {
            "user_id": a.user_id,
            "login": a.login,
            "display_name": a.display_name,
            "bot_score": a.bot_score,
            "is_bot": a.is_bot,
            "bot_reasons": a.bot_reasons,
            "message_count": a.message_count,
        }
        for a in top_bots_res.scalars().all()
    ]

    # Bot score distribution
    dist_res = await db.execute(
        select(
            case(
                (UserActivity.bot_score < 15, "human"),
                (UserActivity.bot_score < 30, "possible"),
                (UserActivity.bot_score < 50, "suspicious"),
                (UserActivity.bot_score < 75, "likely_bot"),
                else_="definite_bot",
            ).label("category"),
            func.count(UserActivity.id).label("count"),
        )
        .where(UserActivity.streamer_id == streamer_id)
        .group_by("category")
    )
    distribution = {r[0]: r[1] for r in dist_res.all()}

    return {
        "total_users": total_users,
        "bot_count": bot_count,
        "suspicious_count": suspicious_count,
        "bot_percentage": round(bot_count / total_users * 100, 1) if total_users > 0 else 0,
        "top_bots": top_bots,
        "distribution": distribution,
    }


@app.get("/api/analytics/bots")
async def analytics_bots(
    db: AsyncSession = Depends(get_async_session),
):
    """Global bot analysis overview."""
    total_users = (await db.execute(select(func.count(ChatUser.id)))).scalar() or 0
    total_bots = (await db.execute(select(func.count(ChatUser.id)).where(ChatUser.is_bot.is_(True)))).scalar() or 0
    total_activities = (await db.execute(select(func.count(UserActivity.id)))).scalar() or 0
    total_bot_activities = (await db.execute(select(func.count(UserActivity.id)).where(UserActivity.is_bot.is_(True)))).scalar() or 0

    # Top bots globally
    res = await db.execute(
        select(ChatUser)
        .where(ChatUser.bot_score > 0)
        .order_by(ChatUser.bot_score.desc())
        .limit(20)
    )
    top_bots = [
        {
            "twitch_user_id": u.twitch_user_id,
            "login": u.login,
            "display_name": u.display_name,
            "bot_score": u.bot_score,
            "is_bot": u.is_bot,
            "bot_reasons": u.bot_reasons,
            "total_messages": u.total_messages,
            "total_channels": u.total_channels,
        }
        for u in res.scalars().all()
    ]

    # Bot score distribution
    dist_res = await db.execute(
        select(
            case(
                (ChatUser.bot_score < 15, "human"),
                (ChatUser.bot_score < 30, "possible"),
                (ChatUser.bot_score < 50, "suspicious"),
                (ChatUser.bot_score < 75, "likely_bot"),
                else_="definite_bot",
            ).label("category"),
            func.count(ChatUser.id).label("count"),
        )
        .group_by("category")
    )
    distribution = {r[0]: r[1] for r in dist_res.all()}

    return {
        "total_users": total_users,
        "total_bots": total_bots,
        "total_activities": total_activities,
        "total_bot_activities": total_bot_activities,
        "bot_percentage": round(total_bots / total_users * 100, 1) if total_users > 0 else 0,
        "top_bots": top_bots,
        "distribution": distribution,
    }



@app.get("/api/streamers/{streamer_id}/bot-report")
async def get_bot_report(
    streamer_id: int,
    db: AsyncSession = Depends(get_async_session),
):
    """Generate a comprehensive bot detection report for a streamer."""
    report = await bot_detector.generate_streamer_report(db, streamer_id)
    return report


@app.get("/api/streamers/{streamer_id}/bot-detection-report")
async def get_bot_detection_report(
    streamer_id: int,
    db: AsyncSession = Depends(get_async_session),
):
    """Generate the full 7-step JSON bot detection report per the specification.

    Returns a detailed report with:
    - Streamer metadata
    - Time-series analysis (std dev, CV, growth rate, plateau, peak time)
    - Chat analytics (MPM, unique users, duplicates, entropy, spam, reply rate)
    - Account quality (age, new ratio, avatar ratio, cluster dates)
    - Technical analysis (if available)
    - Comparative analysis (deviation from 30d avg, raids)
    - Verdict (0-3 level: Organic/Suspicious/Likely Botting/Confirmed Botting)
    - Evidence (suspicious accounts, viewer history, messages, spikes)
    """
    report = await bot_detector.generate_detailed_report(db, streamer_id)
    return report



# ---------------------------------------------------------------------------
# Obsidian Export
# ---------------------------------------------------------------------------
@app.get("/api/export/obsidian")
async def export_obsidian(db: AsyncSession = Depends(get_async_session)):
    """Export complete bot detection archive in Obsidian markdown format."""
    md = await export_obsidian_archive(db)
    return PlainTextResponse(md, media_type="text/markdown")


@app.get("/api/export/obsidian/{streamer_id}")
async def export_obsidian_streamer_endpoint(
    streamer_id: int,
    db: AsyncSession = Depends(get_async_session),
):
    """Export a single streamer's bot report in Obsidian markdown format."""
    md = await export_obsidian_streamer(db, streamer_id)
    return PlainTextResponse(md, media_type="text/markdown")


# ---------------------------------------------------------------------------
# Comprehensive Bot Dashboard
# ---------------------------------------------------------------------------
@app.get("/api/analytics/bot-dashboard")
async def bot_dashboard(db: AsyncSession = Depends(get_async_session)):
    """Comprehensive bot dashboard: per-streamer bot counts, global stats, top bots."""
    # Get all streamers
    res = await db.execute(select(Streamer).order_by(Streamer.display_name))
    streamers = res.scalars().all()

    streamer_bots = []
    for s in streamers:
        res = await db.execute(
            select(
                func.count(UserActivity.id).label("total"),
                func.sum(case((UserActivity.is_bot.is_(True), 1), else_=0)).label("bots"),
                func.sum(case((UserActivity.bot_score >= 30, 1), else_=0)).label("suspicious"),
                func.avg(UserActivity.bot_score).label("avg_score"),
                func.sum(UserActivity.message_count).label("total_msgs"),
            ).where(UserActivity.streamer_id == s.id)
        )
        row = res.first()
        total = row[0] or 0
        bots = row[1] or 0
        suspicious = row[2] or 0
        avg_score = row[3] or 0
        total_msgs = row[4] or 0

        streamer_bots.append({
            "streamer_id": s.id,
            "login": s.login,
            "display_name": s.display_name,
            "profile_image_url": s.profile_image_url,
            "is_live": s.is_live,
            "current_viewers": s.current_viewers,
            "total_users": total,
            "bot_count": bots,
            "suspicious_count": suspicious,
            "bot_percentage": round(bots / total * 100, 1) if total > 0 else 0,
            "avg_bot_score": round(avg_score, 1),
            "total_messages": total_msgs,
        })

    # Sort by bot_count descending
    streamer_bots.sort(key=lambda x: x["bot_count"], reverse=True)

    # Global stats
    total_users_global = sum(s["total_users"] for s in streamer_bots)
    total_bots_global = sum(s["bot_count"] for s in streamer_bots)
    total_msgs_global = sum(s["total_messages"] for s in streamer_bots)

    # Top bots globally
    res = await db.execute(
        select(
            ChatUser.twitch_user_id,
            ChatUser.login,
            ChatUser.display_name,
            ChatUser.bot_score,
            ChatUser.is_bot,
            ChatUser.total_messages,
            ChatUser.total_channels,
        )
        .where(ChatUser.bot_score > 0)
        .order_by(ChatUser.bot_score.desc())
        .limit(20)
    )
    top_bots = [
        {
            "twitch_user_id": r[0],
            "login": r[1],
            "display_name": r[2],
            "bot_score": r[3],
            "is_bot": r[4],
            "total_messages": r[5],
            "total_channels": r[6],
        }
        for r in res.all()
    ]

    # Distribution
    res = await db.execute(
        select(
            case(
                (ChatUser.bot_score < 15, "human"),
                (ChatUser.bot_score < 30, "possible"),
                (ChatUser.bot_score < 50, "suspicious"),
                (ChatUser.bot_score < 75, "likely_bot"),
                else_="definite_bot",
            ).label("category"),
            func.count(ChatUser.id).label("count"),
        )
        .group_by("category")
    )
    distribution = {r[0]: r[1] for r in res.all()}

    return {
        "streamers": streamer_bots,
        "global_stats": {
            "total_streamers": len(streamers),
            "total_users": total_users_global,
            "total_bots": total_bots_global,
            "total_messages": total_msgs_global,
            "bot_percentage": round(total_bots_global / total_users_global * 100, 1) if total_users_global > 0 else 0,
        },
        "top_bots": top_bots,
        "distribution": distribution,
    }


# ---------------------------------------------------------------------------
# Audience adjacency — who appears in whose chat (view-bot forensics)
# ---------------------------------------------------------------------------
# Well-known moderation/service bots: present in thousands of channels at
# once by design, must never be counted as a view-botting signal.
SERVICE_BOTS = {
    "fossabot", "nightbot", "streamelements", "moobot", "soundalerts",
    "commanderroot", "kofistreambot", "wizebot", "streamlabs", "creatisbot",
    "botrixoficial", "sery_bot", "velflix_fresh_bot", "anotherttvviewer",
    "viewerpromotionsbot", "promotionalemissionsbot", "livethreadbot",
    "hexanomebot", "botappfactory", "botrixoficial2", "guardabot",
}


def _audience_window(days: float) -> datetime:
    return datetime.utcnow() - timedelta(days=days)


def _row_dt(v) -> datetime | None:
    """Raw-SQL timestamps arrive as str (SQLite); normalize to naive UTC."""
    if isinstance(v, datetime):
        return v.replace(tzinfo=None) if v.tzinfo else v
    if isinstance(v, str):
        try:
            return datetime.fromisoformat(v).replace(tzinfo=None)
        except ValueError:
            return None
    return None


def _row_iso(v) -> str | None:
    d = _row_dt(v)
    return d.isoformat() if d else None


@app.get("/api/analytics/audience-overlap")
async def audience_overlap(
    days: float = Query(7, gt=0, le=90, description="Analysis window in days"),
    db: AsyncSession = Depends(get_async_session),
):
    """Pairwise audience adjacency between all tracked streamers.

    For every pair: how many distinct users chatted in BOTH channels within
    the window, and the Jaccard coefficient shared/(union). A high overlap
    between unrelated channels is the strongest view-botting signal.
    """
    since = _audience_window(days)

    res = await db.execute(
        select(Streamer.id, Streamer.login, Streamer.display_name)
        .where(Streamer.is_tracked.is_(True))
        .order_by(Streamer.display_name)
    )
    streamers = [{"id": r[0], "login": r[1], "display_name": r[2]} for r in res.all()]
    ids = [s["id"] for s in streamers]
    if not ids:
        return {"days": days, "streamers": [], "pairs": []}

    # Unique users per channel within window
    res = await db.execute(
        select(ChatMessage.streamer_id, func.count(func.distinct(ChatMessage.user_id)))
        .where(ChatMessage.timestamp >= since, ChatMessage.user_id != "")
        .group_by(ChatMessage.streamer_id)
    )
    unique = {r[0]: r[1] for r in res.all()}

    # Pairwise intersections.
    # Aggregate per (user, channel) FIRST so the self-join stays cheap as the
    # message table grows; the distinct set is orders of magnitude smaller.
    raw = await db.execute(sql_text("""
        WITH uc AS (
            SELECT DISTINCT user_id, streamer_id
            FROM chat_messages
            WHERE timestamp >= :since AND user_id != ''
        )
        SELECT a.streamer_id AS a, b.streamer_id AS b,
               COUNT(*) AS shared
        FROM uc a
        JOIN uc b ON a.user_id = b.user_id AND a.streamer_id < b.streamer_id
        GROUP BY a.streamer_id, b.streamer_id
    """), {"since": since})
    pairs = []
    for a_id, b_id, shared in raw.all():
        ua, ub = unique.get(a_id, 0), unique.get(b_id, 0)
        union = ua + ub - shared
        pairs.append({
            "a_id": a_id, "b_id": b_id, "shared_users": shared,
            "jaccard": round(shared / union, 4) if union else 0,
        })

    return {
        "days": days,
        "streamers": [{**s, "unique_users": unique.get(s["id"], 0)} for s in streamers],
        "pairs": pairs,
    }


@app.get("/api/streamers/{streamer_id}/audience-detail")
async def audience_detail(
    streamer_id: int,
    days: float = Query(7, gt=0, le=90),
    top: int = Query(25, le=100),
    db: AsyncSession = Depends(get_async_session),
):
    """Drill-down for one streamer: with which other channels the audience is
    shared and WHO those users are (message counts on both sides + bot score).
    """
    since = _audience_window(days)
    s = await db.get(Streamer, streamer_id)
    if not s:
        raise HTTPException(404, "Streamer not found")

    others_res = await db.execute(
        select(Streamer).where(Streamer.is_tracked.is_(True), Streamer.id != streamer_id)
    )
    others = others_res.scalars().all()

    # Bot scores for later enrichment
    bot_res = await db.execute(select(ChatUser.twitch_user_id, ChatUser.bot_score, ChatUser.is_bot))
    bot_scores = {r[0]: (r[1] or 0, bool(r[2])) for r in bot_res.all()}

    result_others = []
    for o in others:
        rows = await db.execute(sql_text("""
            SELECT m.user_id,
                   MAX(m.user_login) AS login, MAX(m.user_display) AS display,
                   SUM(CASE WHEN m.streamer_id = :sid THEN 1 ELSE 0 END) AS cnt_a,
                   SUM(CASE WHEN m.streamer_id = :oid THEN 1 ELSE 0 END) AS cnt_b,
                   MIN(m.timestamp) AS first_seen, MAX(m.timestamp) AS last_seen
            FROM chat_messages m
            WHERE m.streamer_id IN (:sid, :oid) AND m.timestamp >= :since AND m.user_id != ''
            GROUP BY m.user_id
            HAVING cnt_a > 0 AND cnt_b > 0
            ORDER BY cnt_a + cnt_b DESC
            LIMIT :top
        """), {"sid": streamer_id, "oid": o.id, "since": since, "top": top})
        users = []
        for uid, login, display, ca, cb, first_ts, last_ts in rows.all():
            score, is_bot = bot_scores.get(uid, (0, False))
            users.append({
                "user_id": uid, "login": login, "display_name": display,
                "msgs_here": int(ca or 0), "msgs_there": int(cb or 0),
                "first_seen": _row_iso(first_ts), "last_seen": _row_iso(last_ts),
                "bot_score": score, "is_bot": is_bot,
            })
        total_shared = len(users)
        if users and total_shared == top:
            # approximate: at least `top` shared users exist
            total_shared = top
        if users:
            result_others.append({
                "other_id": o.id, "login": o.login, "display_name": o.display_name,
                "shared_count": total_shared,
                "bots_among": sum(1 for u in users if u["is_bot"]),
                "users": users,
            })

    result_others.sort(key=lambda x: x["shared_count"], reverse=True)
    return {"streamer_id": streamer_id, "days": days, "others": result_others}


@app.get("/api/analytics/travelers")
async def audience_travelers(
    days: float = Query(7, gt=0, le=90),
    min_channels: int = Query(3, ge=2, le=50),
    limit: int = Query(30, le=100),
    db: AsyncSession = Depends(get_async_session),
):
    """Top 'migrant' users: chatting in many tracked channels within window.

    A user active in 5+ unrelated chats is almost certainly a bot-farm client
    serving multiple streamers.
    """
    since = _audience_window(days)
    rows = await db.execute(sql_text("""
        SELECT m.user_id,
               MAX(m.user_login) AS login, MAX(m.user_display) AS display,
               COUNT(DISTINCT m.streamer_id) AS channels,
               COUNT(*) AS messages,
               MIN(m.timestamp) AS first_seen, MAX(m.timestamp) AS last_seen
        FROM chat_messages m
        WHERE m.timestamp >= :since AND m.user_id != ''
        GROUP BY m.user_id
        HAVING COUNT(DISTINCT m.streamer_id) >= :mc
           AND lower(MAX(m.user_login)) NOT IN (SELECT value FROM json_each(:bots))
        ORDER BY channels DESC, messages DESC
        LIMIT :limit
    """), {"since": since, "mc": min_channels, "limit": limit,
           "bots": json.dumps([b.lower() for b in SERVICE_BOTS])})

    out = []
    for uid, login, display, ch_cnt, msgs, first_ts, last_ts in rows.all():
        # channel breakdown
        ch_rows = await db.execute(sql_text("""
            SELECT m.streamer_id, s.login, s.display_name,
                   COUNT(*) AS cnt, MAX(m.timestamp) AS last_seen
            FROM chat_messages m JOIN streamers s ON s.id = m.streamer_id
            WHERE m.user_id = :uid AND m.timestamp >= :since
            GROUP BY m.streamer_id
            ORDER BY cnt DESC
        """), {"uid": uid, "since": since})
        channels = [
            {"streamer_id": cid, "login": clog, "display_name": cdisp,
             "messages": int(cnt), "last_seen": _row_iso(ls)}
            for cid, clog, cdisp, cnt, ls in ch_rows.all()
        ]
        cu = await db.execute(
            select(ChatUser.bot_score, ChatUser.is_bot).where(ChatUser.twitch_user_id == uid)
        )
        row = cu.first()
        score, is_bot = (row[0] or 0, bool(row[1])) if row else (0, False)
        out.append({
            "user_id": uid, "login": login, "display_name": display,
            "channels": int(ch_cnt), "messages": int(msgs),
            "first_seen": _row_iso(first_ts),
            "last_seen": _row_iso(last_ts),
            "bot_score": score, "is_bot": is_bot,
            "channel_list": channels,
        })
    return {"days": days, "min_channels": min_channels, "travelers": out}


@app.get("/api/analytics/co-presence")
async def audience_co_presence(
    minutes: int = Query(10, ge=2, le=120),
    gap_seconds: int = Query(180, ge=30, le=900),
    db: AsyncSession = Depends(get_async_session),
):
    """Smoking gun: users writing in TWO+ different chats right now.

    Only counts as co-presence when messages interleave within gap_seconds —
    a human cannot meaningfully chat in several streams at once.
    """
    since = datetime.utcnow() - timedelta(minutes=minutes)
    rows = await db.execute(sql_text("""
        SELECT m.user_id, m.streamer_id, s.login, s.display_name,
               MIN(m.timestamp) AS first_seen, MAX(m.timestamp) AS last_seen,
               COUNT(*) AS msgs
        FROM chat_messages m JOIN streamers s ON s.id = m.streamer_id
        WHERE m.timestamp >= :since AND m.user_id != ''
        GROUP BY m.user_id, m.streamer_id
    """), {"since": since})

    per_user: dict[str, list[dict]] = {}
    for uid, sid, slogin, sdisp, fts, lts, msgs in rows.all():
        fdt, ldt = _row_dt(fts), _row_dt(lts)
        if not fdt or not ldt:
            continue
        per_user.setdefault(uid, []).append({
            "streamer_id": sid, "login": slogin, "display_name": sdisp,
            "first_seen": fdt, "last_seen": ldt, "messages": int(msgs),
        })

    # fetch logins/displays for these users
    uids = [u for u, chans in per_user.items() if len(chans) >= 2]
    if not uids:
        return {"minutes": minutes, "found": 0, "users": []}
    info_rows = await db.execute(sql_text("""
        SELECT DISTINCT user_id, MAX(user_login), MAX(user_display)
        FROM chat_messages WHERE timestamp >= :since AND user_id IN (
            SELECT value FROM json_each(:uids)
        ) GROUP BY user_id
    """), {"since": since, "uids": json.dumps(uids)})
    names = {r[0]: (r[1], r[2]) for r in info_rows.all()}

    users_out = []
    for uid in uids:
        chans = sorted(per_user[uid], key=lambda c: c["last_seen"], reverse=True)
        # Co-presence: two different channels whose activity windows overlap
        # or whose last messages are within gap_seconds of each other.
        simultaneous = False
        for i in range(len(chans)):
            for j in range(i + 1, len(chans)):
                a, b = chans[i], chans[j]
                latest_start = max(a["first_seen"], b["first_seen"])
                earliest_end = min(a["last_seen"], b["last_seen"])
                overlap = (earliest_end - latest_start).total_seconds()
                delta = abs((a["last_seen"] - b["last_seen"]).total_seconds())
                if overlap > 0 or delta <= gap_seconds:
                    simultaneous = True
                    break
            if simultaneous:
                break
        login, display = names.get(uid, ("", ""))
        if login.lower() in SERVICE_BOTS:
            continue
        cu = await db.execute(select(ChatUser.bot_score, ChatUser.is_bot).where(ChatUser.twitch_user_id == uid))
        row = cu.first()
        score, is_bot = (row[0] or 0, bool(row[1])) if row else (0, False)
        users_out.append({
            "user_id": uid, "login": login, "display_name": display,
            "bot_score": score, "is_bot": is_bot,
            "simultaneous": simultaneous,
            "channels": [
                {
                    "streamer_id": c["streamer_id"], "login": c["login"],
                    "display_name": c["display_name"], "messages": c["messages"],
                    "first_seen": c["first_seen"].isoformat(),
                    "last_seen": c["last_seen"].isoformat(),
                }
                for c in chans
            ],
        })
    users_out.sort(key=lambda x: (not x["simultaneous"], -x["bot_score"]))
    return {"minutes": minutes, "gap_seconds": gap_seconds, "found": len(users_out), "users": users_out}


# ---------------------------------------------------------------------------
# Presence — silent lurkers (IRC NAMES snapshots)
# ---------------------------------------------------------------------------
@app.get("/api/analytics/presence-stats")
async def presence_stats(db: AsyncSession = Depends(get_async_session)):
    """Per-channel silent-lurker overview for the current open sessions."""
    res = await db.execute(select(Streamer).where(Streamer.is_tracked.is_(True)))
    streamers = res.scalars().all()
    sess_res = await db.execute(select(StreamSession).where(StreamSession.ended_at.is_(None)))
    open_sessions = {s.streamer_id: s for s in sess_res.scalars().all()}
    since10 = datetime.utcnow() - timedelta(minutes=10)

    out = []
    for s in streamers:
        sess = open_sessions.get(s.id)
        entry = {
            "streamer_id": s.id, "login": s.login, "display_name": s.display_name,
            "is_live": s.is_live, "viewers": s.current_viewers,
            "present_total": 0, "chatters": 0, "silent": 0, "silent_pct": 0,
            "snapshot_size": None, "joins_10m": 0, "parts_10m": 0,
        }
        if sess:
            present = (
                await db.execute(
                    select(func.count(func.distinct(ChatPresence.login))).where(
                        ChatPresence.streamer_id == s.id, ChatPresence.session_id == sess.id
                    )
                )
            ).scalar() or 0
            chatters = (
                await db.execute(
                    select(func.count(func.distinct(ChatMessage.user_login))).where(
                        ChatMessage.streamer_id == s.id, ChatMessage.timestamp >= sess.started_at
                    )
                )
            ).scalar() or 0
            # Silent here = seen in the userlist but never wrote ANYWHERE
            silent = (
                await db.execute(sql_text("""
                    SELECT COUNT(*) FROM chat_presences p
                    WHERE p.streamer_id = :sid AND p.session_id = :sessid
                      AND NOT EXISTS (
                          SELECT 1 FROM chat_messages m WHERE m.user_login = p.login)
                """), {"sid": s.id, "sessid": sess.id})
            ).scalar() or 0
            churn = (
                await db.execute(
                    select(func.sum(ChurnEvent.joins), func.sum(ChurnEvent.parts))
                    .where(ChurnEvent.streamer_id == s.id, ChurnEvent.minute >= since10)
                )
            ).first()
            last_snap = (
                await db.execute(
                    select(ChurnEvent.snapshot_size)
                    .where(ChurnEvent.streamer_id == s.id, ChurnEvent.snapshot_size.isnot(None))
                    .order_by(ChurnEvent.minute.desc())
                    .limit(1)
                )
            ).scalar()
            entry.update({
                "present_total": present, "chatters": chatters, "silent": silent,
                "silent_pct": round(silent / present * 100, 1) if present else 0,
                "joins_10m": int(churn[0] or 0), "parts_10m": int(churn[1] or 0),
                "snapshot_size": last_snap,
            })
        out.append(entry)
    return {"stats": out}


@app.get("/api/analytics/presence-overlap")
async def presence_overlap(
    days: float = Query(7, gt=0, le=90),
    min_shared: int = Query(3, ge=1, le=10000),
    db: AsyncSession = Depends(get_async_session),
):
    """Adjacency of SILENT audiences: logins seen sitting in several chats
    whose presence windows overlap (i.e. potentially at the same time)."""
    since = _audience_window(days)

    res = await db.execute(select(Streamer.id, Streamer.login, Streamer.display_name).where(Streamer.is_tracked.is_(True)))
    streamers = [{"id": r[0], "login": r[1], "display_name": r[2]} for r in res.all()]

    unique_res = await db.execute(
        select(ChatPresence.streamer_id, func.count(func.distinct(ChatPresence.login)))
        .where(ChatPresence.last_seen >= since)
        .group_by(ChatPresence.streamer_id)
    )
    unique = {r[0]: r[1] for r in unique_res.all()}

    raw = await db.execute(sql_text("""
        SELECT p1.streamer_id AS a, p2.streamer_id AS b,
               COUNT(DISTINCT p1.login) AS shared
        FROM chat_presences p1
        JOIN chat_presences p2
          ON p1.login = p2.login AND p1.streamer_id < p2.streamer_id
         AND p1.first_seen <= p2.last_seen AND p2.first_seen <= p1.last_seen
        WHERE p1.last_seen >= :since AND p2.last_seen >= :since
        GROUP BY p1.streamer_id, p2.streamer_id
        HAVING shared >= :ms
    """), {"since": since, "ms": min_shared})

    pairs = []
    for a_id, b_id, shared in raw.all():
        ua, ub = unique.get(a_id, 0), unique.get(b_id, 0)
        union = ua + ub - shared
        pairs.append({
            "a_id": a_id, "b_id": b_id, "shared_users": shared,
            "jaccard": round(shared / union, 4) if union else 0,
        })
    return {
        "days": days,
        "streamers": [{**s, "unique_users": unique.get(s["id"], 0)} for s in streamers],
        "pairs": pairs,
    }


@app.get("/api/analytics/silent-travelers")
async def silent_travelers(
    days: float = Query(7, gt=0, le=90),
    min_channels: int = Query(3, ge=2, le=50),
    limit: int = Query(30, le=100),
    db: AsyncSession = Depends(get_async_session),
):
    """Logins sitting in many channel userlists — without ever typing.

    This is the purest bot-farm signature: a viewer that 'attends' several
    unrelated streams but produces zero messages.
    """
    since = _audience_window(days)
    rows = await db.execute(sql_text("""
        SELECT p.login,
               COUNT(DISTINCT p.streamer_id) AS channels,
               MIN(p.first_seen) AS first_seen, MAX(p.last_seen) AS last_seen,
               SUM(p.samples) AS samples
        FROM chat_presences p
        WHERE p.last_seen >= :since
          AND lower(p.login) NOT IN (SELECT value FROM json_each(:bots))
        GROUP BY lower(p.login)
        HAVING COUNT(DISTINCT p.streamer_id) >= :mc
        ORDER BY channels DESC, samples DESC
        LIMIT :limit
    """), {"since": since, "mc": min_channels, "limit": limit,
           "bots": json.dumps([b.lower() for b in SERVICE_BOTS])})

    out = []
    for login, ch_cnt, first_ts, last_ts, samples in rows.all():
        ch_rows = await db.execute(sql_text("""
            SELECT p.streamer_id, s.login, s.display_name,
                   MIN(p.first_seen), MAX(p.last_seen), SUM(p.samples)
            FROM chat_presences p JOIN streamers s ON s.id = p.streamer_id
            WHERE lower(p.login) = :lg AND p.last_seen >= :since
            GROUP BY p.streamer_id
            ORDER BY MAX(p.last_seen) DESC
        """), {"lg": login.lower(), "since": since})
        channels = [
            {"streamer_id": sid_, "login": clog, "display_name": cdisp,
             "first_seen": _row_iso(fs), "last_seen": _row_iso(ls_), "samples": int(sm or 0)}
            for sid_, clog, cdisp, fs, ls_, sm in ch_rows.all()
        ]
        wrote = (
            await db.execute(
                select(ChatMessage.id).where(ChatMessage.user_login == login).limit(1)
            )
        ).first()
        out.append({
            "login": login,
            "channels": int(ch_cnt),
            "samples": int(samples or 0),
            "first_seen": _row_iso(first_ts),
            "last_seen": _row_iso(last_ts),
            "ever_wrote": bool(wrote),
            "channel_list": channels,
        })
    return {"days": days, "min_channels": min_channels, "travelers": out}


# ---------------------------------------------------------------------------
# AI agents — multi-agent detection suite
# ---------------------------------------------------------------------------
@app.get("/api/agents/status")
async def agents_status():
    ok, model = await agent_llm.available()
    return {
        "statistical_agents": [
            {"id": "baseline", "name": "Базлайн", "status": "online"},
            {"id": "chronobiology", "name": "Хронобиолог", "status": "online"},
            {"id": "cadence", "name": "Каденс-аналитик", "status": "online"},
            {"id": "farms", "name": "Кластеризатор ферм", "status": "online"},
            {"id": "lexicon", "name": "Лексиколог", "status": "online"},
            {"id": "dialogue", "name": "Диалогограф", "status": "online"},
            {"id": "sentinel", "name": "Часовой (реалтайм)", "status": "online"},
        ],
        "llm": {
            "available": ok,
            "model": model,
            "url": _settings.ollama_url,
            "note": None if ok else "Ollama не отвечает — нарратив будет недоступен",
        },
    }


@app.get("/api/agents/farms")
async def agents_farms(
    days: float = Query(30, gt=0, le=180),
    min_size: int = Query(4, ge=2, le=100),
):
    return await agent_farms.scan(days=days, min_size=min_size)


@app.get("/api/agents/baseline")
async def agents_baseline(days: float = Query(7, gt=0, le=90)):
    return await agent_baseline.compute(days=days)


@app.get("/api/agents/chronobiology")
async def agents_chrono(days: float = Query(7, gt=0, le=90)):
    return await agent_chrono.scan(days=days)


@app.get("/api/agents/cadence")
async def agents_cadence(days: float = Query(7, gt=0, le=90)):
    return await agent_cadence.scan(days=days)


@app.get("/api/streamers/{streamer_id}/investigation")
async def agents_investigation(
    streamer_id: int,
    hours: int = Query(24, ge=2, le=168),
    days: float = Query(7, gt=0, le=90),
):
    """Full multi-agent case file: verdict + per-category evidence + LLM dossier."""
    return await investigate(streamer_id, hours=hours, days=days)


# ---------------------------------------------------------------------------
# Viewer anomalies — nameless view-bot forensics on the timeseries itself
# ---------------------------------------------------------------------------
@app.get("/api/streamers/{streamer_id}/viewer-anomalies")
async def viewer_anomalies(
    streamer_id: int,
    hours: int = Query(24, ge=2, le=168),
    db: AsyncSession = Depends(get_async_session),
):
    from app.agents.viewer_anomalies import viewer_flags
    return await viewer_flags(db, streamer_id, hours)


# ---------------------------------------------------------------------------
# Zonian (BestLogs) integration — external chat history
# ---------------------------------------------------------------------------
@app.post("/api/streamers/{streamer_id}/import-zonian", response_model=MessageOut)
async def import_zonian_history(
    streamer_id: int,
    limit: int = Query(2000, ge=10, le=20000),
    db: AsyncSession = Depends(get_async_session),
):
    """Backfill this channel's archive from public log instances.

    Messages are deduplicated by twitch msg id (falls back to
    streamer+user+text+timestamp). User activity counters are updated so the
    audience-adjacency analytics see the imported history too.
    """
    s = await db.get(Streamer, streamer_id)
    if not s:
        raise HTTPException(404, "Streamer not found")

    msgs = await zonian.get_recent_messages(s.login, limit=limit)
    if not msgs:
        raise HTTPException(502, "Внешний сервис логов недоступен или истории нет")

    imported, skipped = await import_recent_messages(db, s.id, s.login, msgs)
    return MessageOut(message=f"Импортировано {imported}, пропущено дубликатов {skipped}")


@app.get("/api/zonian/recent/{login}")
async def zonian_recent(login: str, limit: int = Query(100, ge=1, le=2000)):
    """Preview recent messages of ANY Twitch channel from external logs."""
    msgs = await zonian.get_recent_messages(login.lower(), limit=limit)
    return {
        "login": login.lower(),
        "count": len(msgs),
        "messages": [
            {
                "user_login": m["user_login"], "user_display": m["user_display"],
                "text": m["text"], "timestamp": m["timestamp"].isoformat(),
            } for m in msgs[-limit:]
        ],
    }


@app.get("/api/users/{user_id}/name-history")
async def user_name_history(user_id: str, db: AsyncSession = Depends(get_async_session)):
    """Username change history of an account (renames = classic bot signal)."""
    ref = user_id if user_id.isdigit() else f"login:{user_id}"
    history = await zonian.get_name_history(ref)
    return {
        "user_ref": ref,
        "renames": len(history),
        "history": history,
    }


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------
@app.get("/api/export/streamers")

async def export_streamers(fmt: str = Query("csv", pattern="^(csv|json)$"), db: AsyncSession = Depends(get_async_session)):
    res = await db.execute(select(Streamer).order_by(Streamer.login))
    rows = res.scalars().all()
    data = [StreamerOut.model_validate(s).model_dump() for s in rows]
    return _make_export(data, "streamers", fmt)


@app.get("/api/export/streamers/{streamer_id}/sessions")
async def export_sessions(
    streamer_id: int, fmt: str = Query("csv", pattern="^(csv|json)$"), db: AsyncSession = Depends(get_async_session)
):
    res = await db.execute(
        select(StreamSession)
        .where(StreamSession.streamer_id == streamer_id)
        .options(selectinload(StreamSession.tags))
        .order_by(StreamSession.started_at.desc())
    )
    rows = []
    for s in res.scalars().all():
        d = SessionOut.model_validate(s).model_dump()
        d["tags"] = ",".join(t.name for t in s.tags)
        rows.append(d)
    return _make_export(rows, "sessions", fmt)


@app.get("/api/export/streamers/{streamer_id}/chat")
async def export_chat(
    streamer_id: int, fmt: str = Query("csv", pattern="^(csv|json)$"), db: AsyncSession = Depends(get_async_session)
):
    res = await db.execute(
        select(ChatMessage).where(ChatMessage.streamer_id == streamer_id).order_by(ChatMessage.timestamp.desc()).limit(5000)
    )
    rows = [ChatMessageOut.model_validate(m).model_dump() for m in res.scalars().all()]
    return _make_export(rows, "chat", fmt)


def _make_export(rows: list[dict], name: str, fmt: str) -> Response:
    if fmt == "json":
        return Response(
            content=json.dumps(rows, ensure_ascii=False, indent=2, default=str),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{name}.json"'},
        )
    # CSV
    buf = io.StringIO()
    if rows:
        writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        for r in rows:
            writer.writerow(r)
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{name}.csv"'},
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _parse_ts(ts: str | None) -> datetime | None:
    return parse_ts(ts)


# ---------------------------------------------------------------------------
# Serve frontend (production) — must be last
# ---------------------------------------------------------------------------
if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa(full_path: str) -> HTMLResponse:
        index = FRONTEND_DIST / "index.html"
        return HTMLResponse(index.read_text(encoding="utf-8"))