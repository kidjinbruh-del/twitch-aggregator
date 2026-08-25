"""LLM lane: local Ollama integration for the C-class agents.

Model selection policy (autonomous): prefer qwen2.5 (best Russian output in
the 7B class installed here), fall back through the rest. Everything degrades
gracefully when Ollama is not reachable — statistical agents never depend on
this module.
"""
from __future__ import annotations

import httpx

from app.config import settings
from app.logger import log

MODEL_PRIORITY = [
    "qwen2.5:7b",
    "gemma2:9b",
    "llama3.2:latest",
    "mistral:7b",
    "deepseek-r1:7b",
]

_client: httpx.AsyncClient | None = None
_model_cache: str | None = None


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=5.0))
    return _client


async def aclose() -> None:
    global _client
    if _client and not _client.is_closed:
        await _client.aclose()
    _client = None


async def available() -> tuple[bool, str | None]:
    """(is_available, chosen_model). Chooses the best installed model."""
    global _model_cache
    try:
        r = await _http().get(f"{settings.ollama_url}/api/tags", timeout=4)
        r.raise_for_status()
        installed = {m.get("name") for m in r.json().get("models", [])}
        for want in MODEL_PRIORITY:
            for have in installed:
                if have == want or (have or "").startswith(want.split(":")[0]):
                    _model_cache = have
                    return True, have
        return False, None
    except Exception:
        return False, None


async def generate(prompt: str, system: str | None = None, num_predict: int = 420) -> str | None:
    """One-shot generation on the auto-selected model. None on any failure."""
    ok, model = await available()
    if not ok:
        return None
    payload: dict = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.35, "num_predict": num_predict},
    }
    if system:
        payload["system"] = system
    try:
        r = await _http().post(f"{settings.ollama_url}/api/generate", json=payload)
        r.raise_for_status()
        return (r.json().get("response") or "").strip() or None
    except Exception as exc:
        log.warning("LLM generate failed (%s): %s", model, exc)
        return None
