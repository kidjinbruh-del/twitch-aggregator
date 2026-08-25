"""E2E visual + functional audit of the Twitch Aggregator UI.

Drives a real (visible) Chromium browser through every page, clicks through
interactive elements, captures console errors / failed network requests /
page crashes, and saves screenshots for manual review.

Usage:  venv\\Scripts\\python.exe tests\\e2e\\audit.py
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright, Page, TimeoutError as PWTimeout

BASE = "http://localhost:5173"
SHOTS = Path(__file__).parent / "screenshots"
SHOTS.mkdir(parents=True, exist_ok=True)
REPORT = Path(__file__).parent / "report.json"

issues: list[dict] = []


def issue(page_name: str, kind: str, detail: str) -> None:
    issues.append({"page": page_name, "kind": kind, "detail": detail})
    print(f"  [ISSUE] {page_name}: {kind} — {detail}")


def shot(page: Page, name: str) -> None:
    path = SHOTS / f"{name}.png"
    page.screenshot(path=str(path), full_page=True)
    print(f"  [SHOT] {path.name}")


def attach_listeners(page: Page, name: str) -> None:
    NOISE = ("bluetooth", "Player stopping playback", "usher.ttvnw", "twitchcdn")
    def on_console(m, n=name):
        if m.type != "error":
            return
        if any(s in m.text for s in NOISE):
            return
        issue(n, "console.error", m.text[:300])
    page.on("console", on_console)
    page.on("pageerror", lambda e, n=name: issue(n, "pageerror", str(e)[:300]))
    # Only our API is interesting — external noise (Twitch player CDN,
    # usher.ttvnw.net, k.twitchcdn.net anti-fraud) is not the site's fault.
    def on_response(r, n=name):
        try:
            host = r.url.split("/")[2] if "://" in r.url else ""
        except Exception:
            return
        if r.status >= 400 and ("localhost" in host or "127.0.0.1" in host):
            issue(n, "http", f"{r.status} {r.url[:150]}")
    page.on("response", on_response)


def goto(page: Page, url: str, name: str, wait: str = "domcontentloaded") -> bool:
    try:
        # networkidle is unreachable here: the embedded Twitch player polls
        # its CDN forever, so we settle on DOM-ready + fixed grace period.
        page.goto(url, wait_until=wait, timeout=20000)
        page.wait_for_timeout(2500)
        return True
    except PWTimeout:
        issue(name, "navigation", f"timeout loading {url}")
        return False


def expect(page: Page, selector: str, name: str, what: str) -> None:
    if page.locator(selector).count() == 0:
        issue(name, "missing-ui", f"{what} not found ({selector})")


def safe_click(page: Page, selector: str, name: str, what: str) -> None:
    loc = page.locator(selector)
    if loc.count() == 0:
        issue(name, "missing-ui", f"cannot click {what} ({selector}): not found")
        return
    try:
        loc.first.click(timeout=5000)
        page.wait_for_timeout(700)
    except Exception as exc:
        issue(name, "click-failed", f"{what}: {exc}")


def rotate(ctx, old):
    """Close the previous section's page so its polling stops."""
    try:
        old.close()
    except Exception:
        pass
    return ctx.new_page()


def audit() -> None:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="ru-RU")
        page = ctx.new_page()

        # ---------------- first streamer id/login via API ----------------
        import urllib.request
        streamers = json.loads(urllib.request.urlopen("http://127.0.0.1:8000/api/streamers").read())
        login = streamers[0]["login"] if streamers else None
        sid = streamers[0]["id"] if streamers else None
        user_id_row = None
        try:
            users = json.loads(urllib.request.urlopen(
                "http://127.0.0.1:8000/api/users?limit=1").read())
            user_id_row = users[0]["twitch_user_id"] if users else None
        except Exception:
            pass

        # ---------------- Dashboard ----------------
        print("[1/13] Dashboard")
        page = rotate(ctx, page)
        attach_listeners(page, "dashboard")
        if goto(page, BASE + "/", "dashboard"):
            expect(page, "h1.page-title", "dashboard", "page title")
            expect(page, ".header-nav", "dashboard", "header nav")
            expect(page, ".search-input", "dashboard", "global search")
            expect(page, ".grid-stats .stat-card", "dashboard", "stat cards")
            shot(page, "01-dashboard")
            for label in ["7 дней", "30 дней", "24 часа"]:
                safe_click(page, f"button:has-text('{label}')", "dashboard", f"period {label}")
            shot(page, "01b-dashboard-30d")
            # theme toggle
            safe_click(page, ".header button.btn-icon", "dashboard", "theme toggle")
            page.wait_for_timeout(600)
            shot(page, "01c-dashboard-light")
            safe_click(page, ".header button.btn-icon", "dashboard", "theme toggle back")
            # live card click -> streamer page (checked later)

        # ---------------- Streamer page ----------------
        if login:
            print(f"[2/13] Streamer page ({login})")
            page = rotate(ctx, page)
            attach_listeners(page, "streamer")
            if goto(page, f"{BASE}/streamer/{login}", "streamer"):
                expect(page, ".stat-card", "streamer", "stats summary")
                shot(page, "02-streamer")
                for label in ["7д", "30д"]:
                    safe_click(page, f"button:has-text('{label}')", "streamer", f"period {label}")
                for h in ["24ч", "12ч", "3ч"]:
                    safe_click(page, f".glass >> text=/^{h}$/", "streamer", f"chat window {h}")
                page.wait_for_timeout(1000)
                shot(page, "02b-streamer-chat-window")

        # ---------------- Bot report ----------------
        if sid:
            print("[3/13] Bot report")
            page = rotate(ctx, page)
            attach_listeners(page, "bot-report")
            if goto(page, f"{BASE}/bot-report/{sid}", "bot-report"):
                expect(page, ".grid.grid-2 .glass", "bot-report", "category cards")
                shot(page, "03-bot-report")

        # ---------------- User page ----------------
        if user_id_row:
            print("[4/13] User page")
            page = rotate(ctx, page)
            attach_listeners(page, "user-page")
            if goto(page, f"{BASE}/user/{user_id_row}", "user-page"):
                shot(page, "04-user-page")

        # ---------------- Bots dashboard ----------------
        print("[5/13] Bots dashboard")
        page = rotate(ctx, page)
        attach_listeners(page, "bots")
        if goto(page, BASE + "/bots", "bots"):
            expect(page, ".stat-card", "bots", "global stat cards")
            shot(page, "05-bots-overview")
            safe_click(page, "button:has-text('По стримерам')", "bots", "tab streamers")
            shot(page, "05b-bots-streamers")
            safe_click(page, "button:has-text('Все пользователи')", "bots", "tab users")
            safe_click(page, "input[placeholder='Поиск...']", "bots", "users search")
            page.keyboard.type("a", delay=50)
            page.wait_for_timeout(600)
            shot(page, "05c-bots-users-search")
            safe_click(page, "button:has-text('Все')", "bots", "bot-only filter")

        # ---------------- Chat archive ----------------
        print("[6/13] Chat archive")
        page = rotate(ctx, page)
        attach_listeners(page, "chat")
        if goto(page, BASE + "/chat", "chat"):
            expect(page, ".search-input", "chat", "filters")
            if streamers:
                page.locator("select").first.select_option(str(sid))
                page.wait_for_timeout(1500)
            safe_click(page, "label:has-text('Только команды')", "chat", "command-only checkbox")
            page.wait_for_timeout(800)
            shot(page, "06-chat-archive")

        # ---------------- Analytics ----------------
        print("[7/13] Analytics")
        page = rotate(ctx, page)
        attach_listeners(page, "analytics")
        if goto(page, BASE + "/analytics", "analytics"):
            shot(page, "07-analytics")
            if streamers:
                safe_click(page, f"button.btn-sm:has-text('{streamers[0]['display_name']}')",
                           "analytics", "compare chip")
                page.wait_for_timeout(1500)
                shot(page, "07b-analytics-compare")

        # ---------------- Manage ----------------
        print("[8/13] Manage")
        page = rotate(ctx, page)
        attach_listeners(page, "manage")
        if goto(page, BASE + "/manage", "manage"):
            expect(page, "table.table", "manage", "tracked table")
            shot(page, "08-manage")

        # ---------------- Audience adjacency ----------------
        print("[9/13] Audience")
        page = rotate(ctx, page)
        attach_listeners(page, "audience")
        if goto(page, BASE + "/audience", "audience"):
            expect(page, "h1.page-title", "audience", "page title")
            page.wait_for_timeout(3000)   # matrix + co-presence load
            expect(page, ".matrix-table", "audience", "overlap matrix")
            shot(page, "10-audience")
            safe_click(page, "button:has-text('30 дней')", "audience", "period 30d")
            page.wait_for_timeout(2500)
            shot(page, "10b-audience-30d")

        # ---------------- Viewers browser ----------------
        print("[10/13] Viewers")
        page = rotate(ctx, page)
        attach_listeners(page, "viewers")
        if goto(page, BASE + "/viewers", "viewers"):
            expect(page, "table.table", "viewers", "viewers table")
            page.wait_for_timeout(2500)
            shot(page, "11-viewers")
            safe_click(page, "button:has-text('Боты')", "viewers", "bots filter")
            page.wait_for_timeout(1500)
            shot(page, "11b-viewers-bots")
            safe_click(page, "button:has-text('Молчаливые')", "viewers", "silent filter")
            page.wait_for_timeout(1500)
            shot(page, "11c-viewers-silent")

        # ---------------- Search dropdown ----------------
        print("[11/13] Global search")
        page = rotate(ctx, page)
        attach_listeners(page, "search")
        goto(page, BASE + "/", "search")
        page.locator(".header .search-input").first.click()
        page.keyboard.type("xqc", delay=80)
        try:
            page.wait_for_selector(".search-dropdown .search-item", timeout=8000)
            shot(page, "12-search-dropdown")
        except PWTimeout:
            issue("search", "no-results", "dropdown did not show items for 'xqc'")

        # ---------------- Mobile spot-check ----------------
        print("[12/13] Mobile dashboard")
        mob = ctx.new_page()
        attach_listeners(mob, "mobile-dashboard")
        mob.set_viewport_size({"width": 390, "height": 844})
        if goto(mob, BASE + "/", "mobile-dashboard"):
            shot(mob, "09-mobile-dashboard")
            shot_full = SHOTS / "09b-mobile-viewers.png"
            try:
                goto(mob, BASE + "/viewers", "mobile-viewers")
                shot(mob, "09b-mobile-viewers")
            except Exception:
                pass

        # ---------------- LiveChat on streamer page (WS) ----------------
        print("[13/13] Streamer live chat panel")
        page = rotate(ctx, page)
        attach_listeners(page, "livechat")
        page = rotate(ctx, page)
        if login and goto(page, f"{BASE}/streamer/{login}", "livechat"):
            page.wait_for_timeout(4000)   # ждём живые сообщения по WS
            expect(page, ".live-chat-panel", "livechat", "live chat panel")
            expect(page, ".glass:has-text('Зрители в чате')", "livechat", "presence card")
            expect(page, ".glass:has-text('Аномалии зрителей')", "livechat", "anomalies card")
            shot(page, "13-livechat")

        browser.close()

    REPORT.write_text(json.dumps(issues, ensure_ascii=False, indent=2))
    print(f"\nDone. {len(issues)} issue(s) -> {REPORT}")
    for i in issues:
        print(f" - [{i['kind']}] {i['page']}: {i['detail'][:140]}")


if __name__ == "__main__":
    t0 = time.time()
    audit()
    print(f"Took {time.time() - t0:.1f}s")
