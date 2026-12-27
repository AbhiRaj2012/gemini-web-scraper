import json
import re
import time
from typing import Callable

import httpx
from google import genai
from google.genai import errors, types

from .errors import AuthError, LLMError, QuotaError, TruncatedError
from .settings import MODELS

RETRIES = 3
MAX_WAIT = 65
BLOCKED = {"SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"}


class _ModelUnavailable(LLMError):
    pass


def _error_text(e: errors.APIError) -> str:
    return f"{e.status} {e.message} {json.dumps(e.details, default=str)}"


def _retry_delay(text: str, attempt: int) -> float:
    match = re.search(r'"retryDelay":\s*"([\d.]+)s"', text) or re.search(r"retry in ([\d.]+)s", text)
    return min(float(match.group(1)) + 1 if match else 4 * 2**attempt, MAX_WAIT)


class GeminiClient:
    """Structured-JSON Gemini calls with retries and fallback to other models."""

    def __init__(self, api_key: str, model: str, notify: Callable[[str], None] = lambda _: None, sleep=time.sleep):
        if not api_key:
            raise AuthError("Add your Google API key in the sidebar first.")
        self._client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=180_000))
        self.models = [model] + [m for m in MODELS if m != model]
        self.warnings: list[str] = []
        self._notify = notify
        self._sleep = sleep

    @property
    def model(self) -> str:
        return self.models[0]

    def generate(self, system: str, prompt: str, schema: dict) -> dict:
        last: LLMError | None = None
        while self.models:
            try:
                return self._generate(self.models[0], system, prompt, schema)
            except (_ModelUnavailable, QuotaError) as e:
                last = e
                if len(self.models) == 1:
                    break
                failed = self.models.pop(0)
                self.warnings.append(f"{e} Used {self.models[0]} instead of {failed}.")
                self._notify(f"{failed} is unavailable, switching to {self.models[0]}")
        raise last if isinstance(last, QuotaError) else LLMError(str(last))

    def _generate(self, model: str, system: str, prompt: str, schema: dict) -> dict:
        config = types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_json_schema=schema,
        )
        for attempt in range(RETRIES + 1):
            final = attempt == RETRIES
            try:
                response = self._client.models.generate_content(model=model, contents=prompt, config=config)
                return self._parse(response)
            except errors.APIError as e:
                text = _error_text(e)
                if "API_KEY" in text or "API key" in text or e.code in (401, 403):
                    raise AuthError(f"Google rejected the API key: {e.message}") from None
                if e.code == 404:
                    raise _ModelUnavailable(f"{model} is not available for this API key.") from None
                if e.code == 429:
                    if final or "PerDay" in text or "limit: 0" in text:
                        raise QuotaError(f"The Gemini quota for {model} is used up.") from None
                elif e.code < 500:
                    raise LLMError(f"Gemini rejected the request: {e.message}") from None
                elif final:
                    raise _ModelUnavailable(f"{model} is overloaded.") from None
                delay = _retry_delay(text, attempt)
                self._notify(f"Gemini is busy (HTTP {e.code}), retrying in {delay:.0f}s")
            except httpx.HTTPError as e:
                if final:
                    raise LLMError(f"Could not reach the Gemini API: {type(e).__name__}") from None
                delay = _retry_delay("", attempt)
                self._notify(f"Connection problem, retrying in {delay:.0f}s")
            self._sleep(delay)
        raise LLMError("Gemini did not answer.")

    @staticmethod
    def _parse(response) -> dict:
        if not response.candidates:
            raise LLMError("Gemini refused to process this page.")
        reason = getattr(response.candidates[0].finish_reason, "name", "") or ""
        if reason == "MAX_TOKENS":
            raise TruncatedError("The answer was too long for one request.")
        if reason in BLOCKED:
            raise LLMError(f"Gemini blocked the answer ({reason}).")
        try:
            data = json.loads(response.text or "")
        except ValueError:
            raise LLMError("Gemini returned an unreadable answer.") from None
        if not isinstance(data, dict):
            raise LLMError("Gemini returned an unexpected answer.")
        return data
