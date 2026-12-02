"""Minimal OpenAI-compatible chat client using only the standard library.

DeepSeek exposes an OpenAI-compatible ``/chat/completions`` endpoint.  This
client exists so the project does not need to add an LLM SDK dependency, and
so the API key is passed explicitly in one place rather than inherited from
unrelated environment variables.

It never logs the API key and returns the small ``choices[0].message.content``
shape that the proposal compiler expects.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from types import SimpleNamespace
from typing import Any

from finval.llm.proposal import LLMConfig


class _Completions:
    def __init__(self, owner: "OpenAICompatibleClient") -> None:
        self._owner = owner

    def create(
        self,
        *,
        model: str,
        temperature: float,
        max_tokens: int,
        messages: list[dict[str, str]],
    ) -> Any:
        payload = {
            "model": model,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "messages": messages,
            "stream": False,
        }
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        url = f"{self._owner.config.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._owner.config.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        last_error: Exception | None = None
        for attempt in range(self._owner.config.max_retries + 1):
            request = urllib.request.Request(url, data=data, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(
                    request, timeout=self._owner.config.timeout
                ) as response:
                    body = response.read().decode("utf-8")
                parsed = json.loads(body)
                content = parsed["choices"][0]["message"]["content"]
                if not isinstance(content, str):
                    raise ValueError("LLM response content is not a string")
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
                )
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", errors="replace")[:500]
                last_error = RuntimeError(f"LLM HTTP {exc.code}: {body}")
                if exc.code != 429 and exc.code < 500:
                    break
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = RuntimeError(f"LLM request failed: {exc}")
            except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
                last_error = RuntimeError(f"LLM response is malformed: {exc}")
            if attempt < self._owner.config.max_retries:
                time.sleep(min(2**attempt, 5))
        raise last_error or RuntimeError("LLM request failed")


class _Chat:
    def __init__(self, owner: "OpenAICompatibleClient") -> None:
        self.completions = _Completions(owner)


class OpenAICompatibleClient:
    """Small OpenAI-compatible client with ``chat.completions.create``."""

    def __init__(self, config: LLMConfig) -> None:
        if not config.api_key:
            raise ValueError("LLM API key is required")
        self.config = config
        self.chat = _Chat(self)
