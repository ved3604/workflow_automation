import asyncio
import json
import logging
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


@dataclass
class LLMResponse:
    text: str
    model: str
    provider: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    raw: Dict[str, Any] = field(default_factory=dict)


def extract_json_object(raw_text: str) -> Dict[str, Any]:
    """Safely extract the first valid JSON object from an LLM text response."""
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("LLM returned empty content.")
    # Strip markdown fences if present
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    if fenced:
        text = fenced.group(1)
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    # Fallback: locate outermost {...}
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        parsed = json.loads(text[start : end + 1])
        if isinstance(parsed, dict):
            return parsed
    raise ValueError(f"Could not parse JSON object from LLM response: {text[:240]}")


class LLMClient(ABC):
    provider_name: str = "base"

    @abstractmethod
    async def generate_json(self, system_prompt: str, user_prompt: str, max_tokens: int = 1024) -> LLMResponse:
        ...


class GroqClient(LLMClient):
    provider_name = "groq"

    def __init__(self, api_key: str, model: str, timeout: float = 30.0):
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    async def generate_json(self, system_prompt: str, user_prompt: str, max_tokens: int = 1024) -> LLMResponse:
        if not self.api_key:
            raise RuntimeError("GROQ_API_KEY is not configured.")
        url = "https://api.groq.com/openai/v1/chat/completions"
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.0,
            "max_tokens": max(1024, max_tokens),  # reasoning models need headroom
            "response_format": {"type": "json_object"},
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        last_err: Optional[Exception] = None
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            for attempt in range(3):
                try:
                    resp = await client.post(url, headers=headers, json=payload)
                    if resp.status_code == 429:
                        wait = 2 ** attempt * 1.5
                        logger.warning("Groq 429 rate limit — backing off %.1fs (attempt %d)", wait, attempt + 1)
                        await asyncio.sleep(wait)
                        continue
                    if resp.status_code == 400 and "response_format" in resp.text:
                        payload.pop("response_format", None)
                        continue
                    resp.raise_for_status()
                    data = resp.json()
                    msg = data["choices"][0]["message"]
                    content = (msg.get("content") or "").strip()
                    # Some reasoning models occasionally put text in reasoning if content truncated
                    if not content and msg.get("reasoning"):
                        content = str(msg["reasoning"]).strip()
                    usage = data.get("usage", {})
                    llm_resp = LLMResponse(
                        text=content,
                        model=self.model,
                        provider=self.provider_name,
                        prompt_tokens=usage.get("prompt_tokens", 0),
                        completion_tokens=usage.get("completion_tokens", 0),
                        total_tokens=usage.get("total_tokens", 0),
                        raw=data,
                    )
                    logger.info(
                        "LLM call ok provider=groq model=%s prompt_tok=%d comp_tok=%d total=%d",
                        self.model,
                        llm_resp.prompt_tokens,
                        llm_resp.completion_tokens,
                        llm_resp.total_tokens,
                    )
                    return llm_resp
                except (httpx.HTTPError, KeyError) as exc:
                    last_err = exc
                    if attempt < 2:
                        await asyncio.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"Groq request failed after retries: {last_err}")


class GeminiClient(LLMClient):
    provider_name = "gemini"

    def __init__(self, api_key: str, model: str, timeout: float = 30.0):
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    async def generate_json(self, system_prompt: str, user_prompt: str, max_tokens: int = 1024) -> LLMResponse:
        if not self.api_key:
            raise RuntimeError("GEMINI_API_KEY is not configured.")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        headers = {"x-goog-api-key": self.api_key, "Content-Type": "application/json"}
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": 0.0,
                "maxOutputTokens": max(1024, max_tokens),
                "responseMimeType": "application/json",
            },
        }
        last_err: Optional[Exception] = None
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            for attempt in range(3):
                try:
                    resp = await client.post(url, headers=headers, json=payload)
                    if resp.status_code == 429:
                        wait = 2 ** attempt * 1.5
                        logger.warning("Gemini 429 rate limit — backing off %.1fs (attempt %d)", wait, attempt + 1)
                        await asyncio.sleep(wait)
                        continue
                    resp.raise_for_status()
                    data = resp.json()
                    parts = data["candidates"][0]["content"]["parts"]
                    content = "".join(p.get("text", "") for p in parts).strip()
                    usage = data.get("usageMetadata", {})
                    llm_resp = LLMResponse(
                        text=content,
                        model=self.model,
                        provider=self.provider_name,
                        prompt_tokens=usage.get("promptTokenCount", 0),
                        completion_tokens=usage.get("candidatesTokenCount", 0),
                        total_tokens=usage.get("totalTokenCount", 0),
                        raw=data,
                    )
                    logger.info(
                        "LLM call ok provider=gemini model=%s prompt_tok=%d comp_tok=%d total=%d",
                        self.model,
                        llm_resp.prompt_tokens,
                        llm_resp.completion_tokens,
                        llm_resp.total_tokens,
                    )
                    return llm_resp
                except (httpx.HTTPError, KeyError, IndexError) as exc:
                    last_err = exc
                    if attempt < 2:
                        await asyncio.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"Gemini request failed after retries: {last_err}")


class FallbackLLMClient(LLMClient):
    """Tries primary provider first, then falls back cleanly if primary fails."""

    def __init__(self, primary: LLMClient, fallback: Optional[LLMClient] = None):
        self.primary = primary
        self.fallback = fallback
        self.provider_name = primary.provider_name

    async def generate_json(self, system_prompt: str, user_prompt: str, max_tokens: int = 1024) -> LLMResponse:
        try:
            return await self.primary.generate_json(system_prompt, user_prompt, max_tokens=max_tokens)
        except Exception as exc:
            if self.fallback is None:
                raise
            logger.warning(
                "Primary LLM (%s) failed (%s). Falling back to %s.",
                self.primary.provider_name,
                exc,
                self.fallback.provider_name,
            )
            return await self.fallback.generate_json(system_prompt, user_prompt, max_tokens=max_tokens)


class FakeLLMClient(LLMClient):
    """Deterministic stub used in unit/integration tests and CI."""

    provider_name = "fake"

    def __init__(self, responses: Optional[List[str]] = None):
        self.responses = list(responses or [])
        self.calls: List[Dict[str, str]] = []

    async def generate_json(self, system_prompt: str, user_prompt: str, max_tokens: int = 1024) -> LLMResponse:
        self.calls.append({"system": system_prompt, "user": user_prompt})
        if self.responses:
            text = self.responses.pop(0)
        else:
            text = json.dumps({"selector": "#missing", "action": "click", "confidence": 0.1, "reason": "no mock response"})
        est_prompt = max(1, (len(system_prompt) + len(user_prompt)) // 4)
        est_comp = max(1, len(text) // 4)
        return LLMResponse(
            text=text,
            model="fake-llm-v1",
            provider="fake",
            prompt_tokens=est_prompt,
            completion_tokens=est_comp,
            total_tokens=est_prompt + est_comp,
        )


def _build_single_client(provider: str) -> Optional[LLMClient]:
    if provider == "groq" and settings.GROQ_API_KEY:
        return GroqClient(settings.GROQ_API_KEY, settings.GROQ_MODEL)
    if provider == "gemini" and settings.GEMINI_API_KEY:
        return GeminiClient(settings.GEMINI_API_KEY, settings.GEMINI_MODEL)
    return None


def get_llm_client() -> LLMClient:
    primary = _build_single_client(settings.LLM_PROVIDER)
    fallback = (
        _build_single_client(settings.LLM_FALLBACK)
        if settings.LLM_FALLBACK and settings.LLM_FALLBACK != settings.LLM_PROVIDER
        else None
    )
    if primary is None and fallback is None:
        logger.warning("No live LLM API key configured — using FakeLLMClient fallback.")
        return FakeLLMClient()
    if primary is None:
        return fallback  # type: ignore[return-value]
    return FallbackLLMClient(primary, fallback)
