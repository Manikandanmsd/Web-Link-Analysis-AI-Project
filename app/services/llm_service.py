"""Unified async LLM client supporting Gemini, OpenAI, Anthropic, and safe fallback."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Optional

import httpx

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)


@dataclass
class LLMResult:
    """Result container from an LLM JSON generation call."""

    data: Optional[dict[str, Any]]
    provider: str
    model: str
    used_fallback: bool = False
    error: Optional[str] = None


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    """Parse a JSON object from raw LLM output, tolerating fenced markdown blocks."""
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("Empty response from LLM.")

    # Strip ```json ... ``` fences if present
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        # Try slicing from first '{' to last '}'
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end <= start:
            raise
        parsed = json.loads(text[start : end + 1])

    if not isinstance(parsed, dict):
        raise ValueError("Expected top-level JSON object from LLM.")
    return parsed


class LLMService:
    """Multi-provider LLM gateway with structured JSON enforcement and graceful fallback."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()

    async def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
    ) -> LLMResult:
        """Call the configured LLM provider and return parsed JSON."""
        provider = self.settings.active_llm_provider()
        if provider == "heuristic":
            return LLMResult(
                data=None,
                provider="heuristic",
                model="deterministic-local-analyzer",
                used_fallback=True,
            )

        try:
            if provider == "gemini":
                data = await self._call_gemini(system_prompt, user_prompt, temperature)
                return LLMResult(data=data, provider="gemini", model=self.settings.GEMINI_MODEL)
            if provider == "openai":
                data = await self._call_openai(system_prompt, user_prompt, temperature)
                return LLMResult(data=data, provider="openai", model=self.settings.OPENAI_MODEL)
            if provider == "anthropic":
                data = await self._call_anthropic(system_prompt, user_prompt, temperature)
                return LLMResult(data=data, provider="anthropic", model=self.settings.ANTHROPIC_MODEL)
        except Exception as exc:
            logger.warning("LLM provider '%s' failed (%s); falling back to heuristic mode.", provider, exc)
            return LLMResult(
                data=None,
                provider="heuristic",
                model="deterministic-local-analyzer",
                used_fallback=True,
                error=str(exc),
            )

        return LLMResult(
            data=None,
            provider="heuristic",
            model="deterministic-local-analyzer",
            used_fallback=True,
        )

    async def _call_gemini(
        self, system_prompt: str, user_prompt: str, temperature: float
    ) -> dict[str, Any]:
        model = self.settings.GEMINI_MODEL
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": temperature,
                "responseMimeType": "application/json",
            },
        }
        async with httpx.AsyncClient(timeout=self.settings.REQUEST_TIMEOUT_SECONDS) as client:
            resp = await client.post(
                url,
                params={"key": self.settings.GEMINI_API_KEY},
                json=payload,
            )
            resp.raise_for_status()
            body = resp.json()

        candidates = body.get("candidates") or []
        if not candidates:
            raise ValueError("Gemini returned no candidates.")
        parts = candidates[0].get("content", {}).get("parts") or []
        text = "".join(part.get("text", "") for part in parts)
        return _extract_json_object(text)

    async def _call_openai(
        self, system_prompt: str, user_prompt: str, temperature: float
    ) -> dict[str, Any]:
        base = self.settings.OPENAI_BASE_URL.rstrip("/")
        url = f"{base}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.settings.OPENAI_API_KEY}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.settings.OPENAI_MODEL,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        async with httpx.AsyncClient(timeout=self.settings.REQUEST_TIMEOUT_SECONDS) as client:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            body = resp.json()

        choices = body.get("choices") or []
        if not choices:
            raise ValueError("OpenAI returned no choices.")
        text = choices[0].get("message", {}).get("content", "")
        return _extract_json_object(text)

    async def _call_anthropic(
        self, system_prompt: str, user_prompt: str, temperature: float
    ) -> dict[str, Any]:
        url = "https://api.anthropic.com/v1/messages"
        headers = {
            "x-api-key": self.settings.ANTHROPIC_API_KEY,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        payload = {
            "model": self.settings.ANTHROPIC_MODEL,
            "max_tokens": 2500,
            "temperature": temperature,
            "system": system_prompt + "\nRespond with valid JSON only.",
            "messages": [{"role": "user", "content": user_prompt}],
        }
        async with httpx.AsyncClient(timeout=self.settings.REQUEST_TIMEOUT_SECONDS) as client:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            body = resp.json()

        content = body.get("content") or []
        text = "".join(
            block.get("text", "") for block in content if block.get("type") == "text"
        )
        return _extract_json_object(text)
