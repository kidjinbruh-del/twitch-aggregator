"""Verdict engine («Следователь»): assembles every agent's evidence about one
streamer into a single weighted verdict per the methodology:

    >=4 categories hit -> Confirmed Botting
     3                 -> Likely Botting
     2                 -> Suspicious
     0-1               -> Organic

Optionally appends an LLM-written dossier (local Ollama) when available.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from sqlalchemy import select, func

from app.database import AsyncSessionLocal
from app.logger import log
from app.models import (
    ChatMessage, ChatUser, OnlineSnapshot, Streamer, UserActivity,
)
from app.agents import llm
from app.agents import baseline as baseline_mod
from app.agents import chronobiology as chrono_mod
from app.agents import cadence as cadence_mod
from app.agents import farms as farms_mod
from app.agents import lexicon as lexicon_mod
from app.agents import dialogue as dialogue_mod
from app.agents.viewer_anomalies import viewer_flags


async def investigate(streamer_id: int, hours: int = 24, days: float = 7) -> dict:
    async with AsyncSessionLocal() as db:
        s = await db.get(Streamer, streamer_id)
        if not s:
            return {"error": "streamer not found"}
        since = datetime.utcnow() - timedelta(hours=hours)

        # --- category 1: timeseries ---
        anomalies = await viewer_flags(db, streamer_id, hours)

        # --- category 2: chat behaviour vs baseline ---
        avg_v = (
            await db.execute(
                select(func.avg(OnlineSnapshot.viewers)).where(
                    OnlineSnapshot.streamer_id == streamer_id,
                    OnlineSnapshot.timestamp >= since,
                )
            )
        ).scalar() or 0
        chatters = (
            await db.execute(
                select(func.count(func.distinct(ChatMessage.user_id))).where(
                    ChatMessage.streamer_id == streamer_id,
                    ChatMessage.timestamp >= since,
                    ChatMessage.user_id != "",
                )
            )
        ).scalar() or 0
        base = await baseline_mod.compute(days=days)
        b = base["buckets"].get(baseline_mod.bucket_for(avg_v), {})
        ratio_flag = None
        if b.get("chatter_ratio_median") and avg_v:
            my_ratio = chatters / avg_v
            if my_ratio < b["chatter_ratio_median"] * 0.4:
                ratio_flag = (
                    f"пишут {my_ratio:.1%} зрителей при базлайне группы "
                    f"{b['chatter_ratio_median']:.1%}"
                )
        dialogue = await dialogue_mod.scan(streamer_id, hours=min(hours, 12))
        cat_chat = bool(ratio_flag) or bool(dialogue.get("flags"))

        # --- category 3: account forensics (fresh share among dated accounts) ---
        dated_q = (
            await db.execute(
                select(func.count(func.distinct(ChatMessage.user_id))).where(
                    ChatMessage.streamer_id == streamer_id,
                    ChatMessage.timestamp >= since,
                    ChatMessage.user_id != "",
                    ChatMessage.user_id.in_(
                        select(ChatUser.twitch_user_id).where(
                            ChatUser.account_created_at.isnot(None)
                        )
                    ),
                )
            )
        ).scalar() or 0
        fresh_q = (
            await db.execute(
                select(func.count(func.distinct(ChatMessage.user_id))).where(
                    ChatMessage.streamer_id == streamer_id,
                    ChatMessage.timestamp >= since,
                    ChatMessage.user_id != "",
                    ChatMessage.user_id.in_(
                        select(ChatUser.twitch_user_id).where(
                            ChatUser.account_created_at >= datetime.utcnow() - timedelta(days=90)
                        )
                    ),
                )
            )
        ).scalar() or 0
        fresh_share = fresh_q / max(dated_q, 1)
        cat_accounts = dated_q > 20 and fresh_share > 0.3

        # --- category 4: network / farms ---
        farms = await farms_mod.scan(days=days)
        member_logins = (
            await db.execute(
                select(UserActivity.login).where(UserActivity.streamer_id == streamer_id)
            )
        ).scalars().all()
        member_set = {m.lower() for m in member_logins}
        touching = [
            f for f in farms["farms"]
            if len(member_set.intersection({m.lower() for m in f["members_sample"]})) >= 2
        ]
        cat_network = any(f["size"] >= 4 for f in touching)

        # --- category 5: lexicon ---
        lex = await lexicon_mod.scan(streamer_id=streamer_id, days=days, top_users=30)
        cat_lexicon = len(lex["template_pairs"]) >= 2 or len(lex["low_diversity"]) >= 5

        categories = {
            "timeseries": {
                "hit": len(anomalies.get("flags", [])) > 0,
                "evidence": [f["detail"] for f in anomalies.get("flags", [])[:5]],
            },
            "chat_behaviour": {
                "hit": cat_chat,
                "evidence": ([ratio_flag] if ratio_flag else []) + dialogue.get("flags", []),
                "dialog_density": dialogue.get("dialog_density"),
            },
            "account_forensics": {
                "hit": cat_accounts,
                "evidence": ([f"{fresh_share:.0%} датированных аккаунтов младше 90 дней"]
                             if cat_accounts else []),
                "fresh_share": round(fresh_share, 3),
            },
            "network_farms": {
                "hit": cat_network,
                "evidence": [
                    f"ферма {f['case_id']}: {f['size']} аккаунтов, сигналы: {', '.join(f['signals'])}"
                    for f in touching[:3]
                ],
            },
            "lexicon": {
                "hit": cat_lexicon,
                "evidence": [
                    f"шаблонные пары: {[p['a']['login'] + '+' + p['b']['login'] for p in lex['template_pairs'][:3]]}"
                ] if lex["template_pairs"] else [],
            },
        }

        hits = sum(1 for c in categories.values() if c["hit"])
        if hits >= 4:
            verdict, color = "confirmed", "#c4001d"
        elif hits == 3:
            verdict, color = "likely", "#ff6600"
        elif hits == 2:
            verdict, color = "suspicious", "#ffaa00"
        else:
            verdict, color = "organic", "#00c7b0"

        result = {
            "streamer_id": streamer_id,
            "login": s.login,
            "display_name": s.display_name,
            "hours": hours,
            "verdict": verdict,
            "verdict_color": color,
            "categories_hit": hits,
            "categories": categories,
            "evidence_blocks": {
                "anomalies": anomalies,
                "dialogue": dialogue,
                "lexicon": {"template_pairs": lex["template_pairs"][:10],
                            "low_diversity": lex["low_diversity"][:10]},
                "cadence_clusters": (await cadence_mod.scan(days=days)).get("cadence_clusters", [])[:6],
                "chronobiology_suspects": [
                    x for x in (await chrono_mod.scan(days=days))["suspects"][:40]
                ],
                "touching_farms": touching[:5],
            },
        }

    # --- optional LLM dossier ---
    ok, model = await llm.available()
    result["llm"] = {"available": ok, "model": model}
    if ok:
        try:
            slim = json.dumps({
                "стример": s.display_name,
                "вердикт_системы": verdict,
                "сработавшие_категории": [k for k, v in categories.items() if v["hit"]],
                "улики": {k: v.get("evidence", [])[:4] for k, v in categories.items()},
            }, ensure_ascii=False)[:3500]
            text = await llm.generate(
                prompt=(
                    "Ты — аналитик по накруткам на Twitch. На основе улик напиши краткое "
                    "досье на русском (5–9 предложений): вердикт, ключевые доказательства, "
                    "возможное невинное объяснение, рекомендация.\n\nУЛИКИ:\n" + slim
                ),
                system="Отвечай только на русском, сухим аналитическим стилем.",
            )
            result["llm"]["dossier"] = text
        except Exception as exc:
            log.warning("LLM dossier failed: %s", exc)

    return result
