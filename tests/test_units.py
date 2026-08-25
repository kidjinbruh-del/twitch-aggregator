"""Unit tests for pure parsing/routing helpers.

Run:  backend/venv/Scripts/python.exe -m pytest tests/test_units.py -v
"""
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

from app.chat_parser import parse_irc_tags, _emote_names_from_ranges, _parse_badges
from app.zonian_client import _parse_irc_line


# ---------------------------------------------------------------- IRC tags
def test_parse_irc_tags_basic():
    tags = parse_irc_tags("@badge-info=subscriber/12;color=#1E90FF;display-name=Bob;emotes=25:0-4")
    assert tags["badge-info"] == "subscriber/12"
    assert tags["color"] == "#1E90FF"
    assert tags["emotes"] == "25:0-4"


def test_parse_irc_tags_escapes():
    # \s -> space, \: -> ;
    tags = parse_irc_tags(r"@display-name=Ann\sLee;msg=\:ok\:")
    assert tags["display-name"] == "Ann Lee"
    assert tags["msg"] == ";ok;"


def test_parse_irc_tags_empty_and_valueless():
    assert parse_irc_tags("") == {}
    tags = parse_irc_tags("@flag")
    assert tags == {"flag": ""}


# ---------------------------------------------------------------- emotes
def test_emote_ranges_multi():
    out = _emote_names_from_ranges("Kappa Kappa PogChamp", "25:0-4,6-10/1902:12-20")
    by_name = {e["name"]: e["count"] for e in out}
    assert by_name.get("Kappa") == 2
    assert by_name.get("PogChamp") == 1


def test_emote_ranges_empty():
    assert _emote_names_from_ranges("hi", "") == []
    assert _emote_names_from_ranges("hi", "bad-format") == []


# ---------------------------------------------------------------- badges
def test_badges_parse():
    b = _parse_badges("subscriber/12,premium/1")
    assert {"name": "subscriber", "version": "12"} in b
    assert {"name": "premium", "version": "1"} in b
    assert len(b) == 2


def test_badges_empty():
    assert _parse_badges("") == []
    assert _parse_badges("weird-no-slash") == []


# ---------------------------------------------------------------- zonian raw IRC lines
def test_zonian_privmsg_full():
    raw = ("@tmi-sent-ts=1700000000000;display-name=Ninja;color=#FF0000;"
           "user-id=123;id=abc-123 :ninja!ninja@ninja.tmi.twitch.tv PRIVMSG #chan :hello world")
    m = _parse_irc_line(raw)
    assert m["user_login"] == "ninja"
    assert m["user_display"] == "Ninja"
    assert m["user_id"] == "123"
    assert m["msg_id"] == "abc-123"
    assert m["text"] == "hello world"
    assert m["is_action"] is False
    assert m["is_command"] is False
    assert m["timestamp"].year == 2023


def test_zonian_action_message():
    a = chr(1)
    raw = (f"@tmi-sent-ts=1700000000000;user-id=5 :userx!userx@u.tmi.twitch.tv "
           f"PRIVMSG #chan :{a}ACTION waves{a}")
    m = _parse_irc_line(raw)
    assert m["is_action"] is True
    assert m["text"] == "waves"


def test_zonian_command_flag():
    raw = "@tmi-sent-ts=1700000000000;user-id=9 :bob!bob@b.tmi.twitch.tv PRIVMSG #c :!discord now"
    m = _parse_irc_line(raw)
    assert m["is_command"] is True
    assert m["text"] == "!discord now"


def test_zonian_non_privmsg_rejected():
    assert _parse_irc_line(":tmi.twitch.tv PING :tmi.twitch.tv") is None
    assert _parse_irc_line(":tmi.twitch.tv 353 me = #c :a b") is None
    assert _parse_irc_line("garbage without colon") is None


# ---------------------------------------------------------------- metrics route normalisation
def test_norm_route_collapses_ids():
    from app.main import _norm_route
    assert _norm_route("/api/streamers/42/chat") == "/api/streamers/{id}/chat"
    assert _norm_route("/api/users/a02339f8-9a0d-4767-a6a9-db9928e1b827/messages") == "/api/users/{id}/messages"
    assert _norm_route("/api/analytics/overview") == "/api/analytics/overview"
    assert _norm_route("/healthz") == "/healthz"
