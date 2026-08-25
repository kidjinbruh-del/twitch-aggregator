"""Twitch public GraphQL client.

Uses the same public GraphQL endpoint (gql.twitch.tv) and web client-id
that twitch.tv itself uses in the browser. No OAuth / paid API required.

Provides:
  * get_channel(login)          -> channel profile + live status
  * get_stream_status(login)    -> live stream metadata (viewers, game, title)
  * search_channels(query)      -> global autocomplete across ALL Twitch users
  * get_top_streams()           -> directory top streams (optional)
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime
from typing import Any

import httpx

from app.config import settings
from app.logger import log


def parse_ts(value) -> "datetime | None":
    """Parse Twitch ISO-8601 timestamps tolerantly.

    Python 3.10 fromisoformat rejects fractional seconds that are not exactly
    3 or 6 digits (Twitch sends e.g. '.24616'); we normalise first.
    """
    if not value:
        return None
    s = str(value).strip().replace("Z", "+00:00")
    m = re.match(r"^(.*\.)(\d+)(.*)$", s)
    if m and len(m.group(2)) != 6:
        s = f"{m.group(1)}{m.group(2).ljust(6, '0')}{m.group(3)}"
    try:
        dt = datetime.fromisoformat(s)
        return dt.replace(tzinfo=None) if dt.tzinfo else dt
    except ValueError:
        return None


class TwitchError(Exception):
    """Raised when Twitch returns an unrecoverable error."""


class TwitchClient:
    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None
        # simple global rate-limit lock
        self._lock = asyncio.Lock()
        self._lanes = {"user": 0.0, "bulk": 0.0, "slow": 0.0}
        self._search_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                headers={
                    "Client-ID": settings.gql_client_id,
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
                    "Origin": "https://www.twitch.tv",
                    "Referer": "https://www.twitch.tv/",
                },
                timeout=httpx.Timeout(15.0, connect=10.0),
            )
        return self._client

    async def _gql(self, query: str, variables: dict[str, Any] | None = None, lane: str = "slow") -> dict[str, Any]:
        """Execute a single GraphQL query against the public endpoint.

        Independent pacing lanes share politeness without starving each other:
        - "user": interactive endpoints (search, on-demand profile fills)
        - "bulk": continuous maintenance daemon (profile enrichment)
        - "slow": polling & everything else
        Each lane reserves send-slots independently, so no background volume
        can delay an interactive request beyond its own lane gap.
        """
        gaps = {"user": max(0.15, settings.request_delay / 5),
                "bulk": max(0.20, settings.request_delay / 4),
                "slow": settings.request_delay}
        gap = gaps.get(lane, gaps["slow"])
        async with self._lock:
            loop_t = asyncio.get_event_loop().time()
            wait = max(0.0, gap - (loop_t - self._lanes.get(lane, 0.0)))
            self._lanes[lane] = loop_t + wait

        if wait > 0:
            await asyncio.sleep(wait)

        client = await self._get_client()
        payload = [{"query": query, "variables": variables or {}}]
        try:
            resp = await client.post(settings.gql_url, json=payload)
        except httpx.HTTPError as exc:
            log.error("Twitch GQL request failed: %s", exc)
            raise TwitchError(str(exc)) from exc

        if resp.status_code != 200:
            log.error("Twitch GQL HTTP %s: %s", resp.status_code, resp.text[:300])
            raise TwitchError(f"HTTP {resp.status_code}")

        data = resp.json()
        if isinstance(data, list):
            data = data[0]
        if data.get("errors"):
            log.warning("Twitch GQL errors: %s", data["errors"])
            # return data anyway; caller decides
        return data.get("data", {})

    # ------------------------------------------------------------------
    # Channel profile + live status
    # ------------------------------------------------------------------
    async def get_channel(self, login: str) -> dict[str, Any]:
        """Return full channel info: profile + current stream if live."""
        login = login.strip().lower()
        query = """
        query ChannelShell($login: String!) {
          user(login: $login) {
            id
            login
            displayName
            description
            profileImageURL(width: 300)
            offlineImageURL
            stream {
              id
              viewersCount
              createdAt
              title
              type
              game {
                id
                name
                displayName
              }
              language
              isMature
              tags { id }
            }
          }
        }
        """
        data = await self._gql(query, {"login": login})
        user = data.get("user")
        if not user:
            return {}
        return self._normalise_channel(user)

    @staticmethod
    def _normalise_channel(user: dict[str, Any]) -> dict[str, Any]:
        stream = user.get("stream") or {}
        game = stream.get("game") or {}
        started = stream.get("createdAt")
        # tags come back as list of {"id": "..."} objects
        raw_tags = stream.get("tags", []) or []
        tags = [t.get("id", "") for t in raw_tags if isinstance(t, dict)]
        return {
            "twitch_id": user.get("id", ""),
            "login": user.get("login", ""),
            "display_name": user.get("displayName", ""),
            "description": user.get("description", ""),
            "profile_image_url": user.get("profileImageURL", ""),
            "offline_image_url": user.get("offlineImageURL", ""),
            "banner_image_url": "",
            "broadcaster_type": "",
            "followers": 0,
            "is_live": bool(stream),
            "stream_id": stream.get("id", ""),
            "viewers": stream.get("viewersCount", 0),
            "started_at": started,
            "title": stream.get("title", ""),
            "game_id": game.get("id", ""),
            "game_name": game.get("name", game.get("displayName", "")),
            "language": stream.get("language", ""),
            "is_mature": stream.get("isMature", False),
            "tags": tags,
        }

    # ------------------------------------------------------------------
    # User metadata (for bot detection: account age, avatar, bio)
    # ------------------------------------------------------------------
    async def get_user_info(self, login: str, lane: str = "slow") -> dict[str, Any]:
        """Fetch public account metadata used by the bot detector."""
        login = login.strip().lower()
        gql = """
        query UserAccountInfo($login: String!) {
          user(login: $login) {
            id
            login
            displayName
            createdAt
            profileImageURL(width: 70)
            description
          }
        }
        """
        data = await self._gql(gql, {"login": login}, lane=lane)
        user = data.get("user")
        if not user:
            return {}
        return {
            "twitch_id": user.get("id", ""),
            "login": user.get("login", ""),
            "display_name": user.get("displayName", ""),
            "account_created_at": user.get("createdAt"),
            "profile_image_url": user.get("profileImageURL", ""),
            "bio": user.get("description", ""),
        }

    # ------------------------------------------------------------------
    # Global search (autocomplete across ALL Twitch users)
    # ------------------------------------------------------------------
    async def search_channels(self, query: str, limit: int = 10) -> list[dict[str, Any]]:
        """Search Twitch users/channels globally. Returns up to `limit` results."""
        query = query.strip().lower()
        if not query:
            return []
        # short-lived cache keeps the autocomplete snappy under typing
        import time as _time
        cached = self._search_cache.get(query)
        if cached and _time.monotonic() - cached[0] < 60:
            return cached[1][:limit]
        gql = """
        query SearchResultsPage_SearchResults($query: String!) {
          searchFor(userQuery: $query, platform: "web", target: { index: CHANNEL }) {
            channels {
              items {
                id
                login
                displayName
                profileImageURL(width: 150)
                followers {
                  totalCount
                }
                stream {
                  id
                  viewersCount
                  type
                  game {
                    id
                    name
                    displayName
                  }
                }
              }
            }
          }
        }
        """
        data = await self._gql(gql, {"query": query}, lane="user")
        try:
            items = data["searchFor"]["channels"]["items"]
        except (KeyError, TypeError):
            items = []
        results: list[dict[str, Any]] = []
        for it in items[:limit]:
            stream = it.get("stream") or {}
            game = stream.get("game") or {}
            results.append(
                {
                    "twitch_id": it.get("id", ""),
                    "login": it.get("login", ""),
                    "display_name": it.get("displayName", ""),
                    "avatar": it.get("profileImageURL", ""),
                    "followers": (it.get("followers") or {}).get("totalCount", 0),
                    "is_live": bool(stream),
                    "viewers": stream.get("viewersCount", 0),
                    "game": game.get("name", game.get("displayName", "")),
                }
            )
        self._search_cache[query] = (_time.monotonic(), results)
        if len(self._search_cache) > 200:
            # drop the oldest third to keep the cache bounded
            for k in sorted(self._search_cache, key=lambda k: self._search_cache[k][0])[:70]:
                self._search_cache.pop(k, None)
        return results

    # ------------------------------------------------------------------
    # Top streams (directory) — optional helper
    # ------------------------------------------------------------------
    async def get_top_streams(self, limit: int = 20) -> list[dict[str, Any]]:
        gql = """
        query TopStreams($limit: Int!) {
          streams(first: $limit) {
            edges {
              node {
                id
                viewersCount
                title
                createdAt
                type
                broadcaster {
                  id
                  login
                  displayName
                  profileImageURL(width: 150)
                }
                game {
                  id
                  name
                  displayName
                }
                tags { id }
              }
            }
          }
        }
        """
        data = await self._gql(gql, {"limit": limit})
        try:
            edges = data["streams"]["edges"]
        except (KeyError, TypeError):
            return []
        out = []
        for e in edges:
            n = e.get("node") or {}
            b = n.get("broadcaster") or {}
            g = n.get("game") or {}
            raw_tags = n.get("tags", []) or []
            tag_ids = [t.get("id", "") for t in raw_tags if isinstance(t, dict)]
            out.append(
                {
                    "stream_id": n.get("id", ""),
                    "viewers": n.get("viewersCount", 0),
                    "title": n.get("title", ""),
                    "started_at": n.get("createdAt", ""),
                    "login": b.get("login", ""),
                    "display_name": b.get("displayName", ""),
                    "avatar": b.get("profileImageURL", ""),
                    "game": g.get("name", g.get("displayName", "")),
                    "tags": tag_ids,
                }
            )
        return out

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()


# Singleton
twitch = TwitchClient()