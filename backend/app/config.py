"""Application configuration."""
from __future__ import annotations

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Server
    host: str = "127.0.0.1"
    backend_port: int = 8080
    frontend_port: int = 5173
    # Twitch public GraphQL endpoint (no auth required for public queries
    # when using the web client-id used by twitch.tv itself).
    gql_url: str = "https://gql.twitch.tv/gql"
    gql_client_id: str = "kimne78kx3ncx6brgo4mv6wki5h1ko"  # public web client-id
    # IRC WebSocket endpoint for public chat
    irc_ws_url: str = "wss://irc-ws.chat.twitch.tv:443"
    # Optional authenticated IRC session. Anonymous (justinfan) connections no
    # longer receive the chat userlist from Twitch; a real account token does.
    # Leave empty to stay fully anonymous (messages/events still work).
    irc_nick: str = ""
    irc_oauth_token: str = ""  # without the "oauth:" prefix
    # Silent-viewer presence tracking via periodic IRC NAMES
    presence_interval: int = 300       # seconds between NAMES requests per channel
    presence_retention_days: int = 30  # cleanup horizon for presence tables
    # BestLogs aggregator (public Twitch chat log instances)
    zonian_base_url: str = "https://logs.zonian.dev"
    zonian_timeout: float = 25.0
    # Local LLM (Ollama) for the C-class agents
    ollama_url: str = "http://127.0.0.1:11434"
    # Rate limiting / politeness
    request_delay: float = 1.0  # seconds between Twitch requests per streamer
    max_concurrent_parsers: int = 5
    # Default poll interval for newly added streamers (seconds)
    default_poll_interval: int = 60
    # Public-server guard: cap on total tracked channels
    max_streamers: int = 80
    # WebSocket hub settings
    ws_heartbeat: int = 30
    # Logging
    log_level: str = "INFO"
    log_file: str = "data/parser.log"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()