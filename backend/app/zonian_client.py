"""BestLogs aggregator client (logs.zonian.dev).

Aggregates dozens of public Twitch chat log instances (recent-messages,
justlog/rustlog). We use it for:

- backfilling chat history of a channel even where our own IRC parser
  was not connected (`rm/:channel` returns raw IRC lines identical to
  the ones we parse live);
- checking whether an external archive exists for (channel, user);
- username history of an account — renamed accounts are a classic bot signal.

All endpoints are public, no auth required. Failures are non-fatal.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import httpx

from app.config import settings
from app.logger import log


def _parse_irc_line(raw: str) -> dict[str, Any] | None:
    """Parse one raw IRC PRIVMSG line into a normalized message dict."""
    if " PRIVMSG " not in raw:
        return None
    tags: dict[str, str] = {}
    rest = raw
    if rest.startswith("@"):
        head, _, tail = rest.partition(" ")
        for pair in head[1:].split(";"):
            if "=" in pair:
                k, v = pair.split("=", 1)
                tags[k] = v.replace("\\s", " ")
        rest = tail
    try:
        prefix, after = rest.split(" PRIVMSG ", 1)
        _, text = after.split(" :", 1)
    except ValueError:
        return None
    login = prefix.lstrip(":").split("!", 1)[0]
    is_action = text.startswith("\x01ACTION ") and text.endswith("\x01")
    if is_action:
        text = text[8:-1]
    ts_ms = tags.get("tmi-sent-ts", "")
    try:
        ts = datetime.fromtimestamp(int(ts_ms) / 1000.0, tz=timezone.utc).replace(tzinfo=None)
    except (ValueError, OSError):
        ts = datetime.utcnow()
    return {
        "msg_id": tags.get("id", ""),
        "user_id": tags.get("user-id", ""),
        "user_login": login,
        "user_display": tags.get("display-name", login),
        "user_color": tags.get("color", ""),
        "text": text,
        "is_action": is_action,
        "is_command": text.startswith("!") and len(text) > 1 and not text.startswith("!!"),
        "timestamp": ts,
    }


class ZonianClient:
    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None

    async def _http(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=settings.zonian_base_url,
                timeout=settings.zonian_timeout,
                headers={"User-Agent": "twitch-aggregator/1.1"},
            )
        return self._client

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()
        self._client = None

    # ------------------------------------------------------------------
    # Recent channel messages (raw IRC lines from recent-messages pools)
    # ------------------------------------------------------------------
    async def get_recent_messages(
        self, channel: str, limit: int = 500, after_ms: int | None = None
    ) -> list[dict[str, Any]]:
        """Fetch recent messages of a whole channel, normalized."""
        params: dict[str, Any] = {"limit": max(1, min(limit, 20000))}
        if after_ms:
            params["after"] = int(after_ms)
        try:
            http = await self._http()
            res = await http.get(f"/rm/{channel}", params=params)
            res.raise_for_status()
            data = res.json()
        except Exception as exc:
            log.warning("Zonian rm/%s failed: %s", channel, exc)
            return []
        out = []
        for raw in data.get("messages") or []:
            msg = _parse_irc_line(raw)
            if msg:
                out.append(msg)
        return out

    # ------------------------------------------------------------------
    # Username history (renames are a bot signal)
    # ------------------------------------------------------------------
    async def get_name_history(self, user_ref: str) -> list[dict[str, Any]]:
        """`user_ref` may be a numeric twitch id or 'login:<name>'."""
        try:
            http = await self._http()
            res = await http.get(f"/namehistory/{user_ref}")
            res.raise_for_status()
            data = res.json()
        except Exception as exc:
            log.warning("Zonian namehistory/%s failed: %s", user_ref, exc)
            return []
        return data if isinstance(data, list) else []

    # ------------------------------------------------------------------
    # Does any external instance keep logs for (channel, user)?
    # ------------------------------------------------------------------
    async def has_user_logs(self, channel: str, user: str) -> bool:
        try:
            http = await self._http()
            res = await http.get(
                f"/api/{channel}/{user}", params={"plain": "true"}
            )
            if res.status_code != 200:
                return False
            body = res.text.strip()
            return bool(body) and "not found" not in body.lower() and "no logs" not in body.lower()
        except Exception as exc:
            log.debug("Zonian api/%s/%s failed: %s", channel, user, exc)
            return False


# Singleton
zonian = ZonianClient()
