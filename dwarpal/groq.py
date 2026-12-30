"""A free real model, through Groq. Needs GROQ_API_KEY, which is read from the
environment and never stored or logged.

Groq's free plan costs nothing but allows few calls: a hundred a day, and few
tokens a minute. So calls are counted instead of dollars, answers are kept
short, and a "wait a moment" from Groq is obeyed when the wait is short.
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any

from .budget import Meter

MODEL = os.environ.get("DWARPAL_GROQ_MODEL", "openai/gpt-oss-120b")
NAMES = {"openai/gpt-oss-120b": "GPT-OSS 120B", "openai/gpt-oss-20b": "GPT-OSS 20B", "qwen/qwen3.8-27b": "Qwen 3.8 27B"}
NAME = NAMES.get(MODEL, MODEL.rsplit("/", 1)[-1])
LONGEST_WAIT = 40.0  # seconds. A longer wait means the day's calls are gone.


class ModelError(Exception):
    """Something went wrong at the model. The text is safe to show a visitor."""


class Unavailable(ModelError):
    """The model did not answer. `fresh` means this run had not asked it anything before."""

    def __init__(self, text: str, fresh: bool) -> None:
        super().__init__(text)
        self.fresh = fresh


def _wait(headers: Any) -> float:
    try:
        return max(0.0, float(headers.get("retry-after", "")))
    except ValueError:
        return 5.0


async def ask(meter: Meter, messages: list[dict[str, Any]], *, tools: list[dict[str, Any]] | None = None,
              schema: dict[str, Any] | None = None, max_tokens: int = 1500, effort: str = "low") -> dict[str, Any]:
    """One question. Returns the answer's message."""
    import httpx

    body: dict[str, Any] = {"model": MODEL, "messages": messages, "max_completion_tokens": max_tokens}
    if "gpt-oss" in MODEL:
        body["reasoning_effort"] = effort
    if tools:
        body["tools"] = tools
    if schema:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": schema}}
    url = os.environ.get("GROQ_BASE_URL", "https://api.groq.com/openai/v1") + "/chat/completions"
    fresh, waits, again = meter.calls == 0, 0, 0
    async with httpx.AsyncClient(timeout=60) as web:
        while True:
            meter.check()
            try:
                r = await web.post(url, json=body, headers={"Authorization": f"Bearer {os.environ.get('GROQ_API_KEY', '')}"})
            except httpx.HTTPError as exc:
                meter.tick()
                raise Unavailable(f"{NAME} could not be reached.", fresh) from exc
            if r.status_code == 429:
                wait = _wait(r.headers)
                if wait > LONGEST_WAIT:
                    raise Unavailable("Today's free AI calls are used up.", fresh)
                if waits >= 4:
                    raise Unavailable(f"{NAME} is busy right now. Try again in a minute.", fresh)
                waits += 1
                await asyncio.sleep(wait + 0.5)
                continue
            meter.tick()
            if r.status_code == 200:
                break
            if again < 1 and (r.status_code >= 500 or r.status_code in (400, 422)):
                again += 1  # now and then the model writes a tool call or an answer that Groq cannot read
                await asyncio.sleep(1)
                continue
            if r.status_code in (401, 403):
                raise Unavailable("Groq refused the API key set for Dwarpal.", fresh)
            if r.status_code >= 500:
                raise Unavailable(f"{NAME} could not answer (error {r.status_code}).", fresh)
            raise ModelError(f"{NAME} could not answer (error {r.status_code}).")
    choice = r.json()["choices"][0]
    if choice.get("finish_reason") not in ("stop", "tool_calls"):
        raise ModelError(f"{NAME} stopped early ({choice.get('finish_reason')}).")
    return choice["message"]


async def structured(meter: Meter, system: str, messages: list[dict[str, Any]], schema: dict[str, Any], **how: Any) -> tuple[dict[str, Any], str]:
    """An answer in a fixed form, and its text for the conversation."""
    said = (await ask(meter, [{"role": "system", "content": system}, *messages], schema=schema, **how)).get("content") or ""
    try:
        return json.loads(said), said
    except ValueError as exc:
        raise ModelError(f"{NAME} gave an answer that could not be read.") from exc
