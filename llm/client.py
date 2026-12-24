"""Доступ к Qwen через бесплатные облачные сервисы. Не ответил первый — пробуем следующий.

Тексты запросов и ответов не пишем ни в логи, ни в исключения: там могут быть идеи студентов.
"""

import asyncio
import json
import logging
import os
import re
from dataclasses import dataclass, field
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)
logger = logging.getLogger(__name__)
TIMEOUT = 20
MAX_WAIT = 6  # дольше ждать лимит не заставляем: лучше спросить запасной сервис


class LLMError(Exception):
    """Ни один сервис не дал пригодного ответа."""


@dataclass(frozen=True)
class Provider:
    name: str
    url: str
    key: str = field(repr=False)
    model: str
    strict: bool  # сервис сам следит, чтобы ответ соответствовал схеме


def providers() -> list[Provider]:
    env = lambda name, default="": os.getenv(name, "").strip() or default  # noqa: E731
    found = []
    if key := env("LLM_API_KEY"):
        found.append(Provider("Groq", env("LLM_BASE_URL", "https://api.groq.com/openai/v1"), key, env("LLM_MODEL", "qwen/qwen3.8-27b"), True))
    account, token = env("CLOUDFLARE_ACCOUNT_ID"), env("CLOUDFLARE_API_TOKEN")
    if account and token:
        found.append(Provider("Cloudflare", f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1", token,
                              env("CLOUDFLARE_MODEL", "@cf/qwen/qwen3-30b-a3b-fp8"), False))
    return found


def strict_schema(model: type[BaseModel]) -> dict:
    """Строгий режим требует, чтобы все поля были обязательными, а лишние запрещены."""
    def close(node: object) -> object:
        if isinstance(node, list):
            return [close(item) for item in node]
        if not isinstance(node, dict):
            return node
        node = {key: close(value) for key, value in node.items() if key not in {"default", "title"} or isinstance(value, dict)}
        if node.get("type") == "object":
            node |= {"required": list(node["properties"]), "additionalProperties": False}
        return node
    return close(model.model_json_schema())


def _body(provider: Provider, system: str, user: str, schema: type[BaseModel], max_tokens: int) -> dict:
    body = {"model": provider.model, "temperature": 0.2, "max_tokens": max_tokens}
    if provider.strict:
        body |= {"reasoning_effort": "none", "response_format": {
            "type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": strict_schema(schema)}}}
    else:
        system += "\n\nОтветь только JSON по этой схеме, без пояснений:\n" + json.dumps(strict_schema(schema), ensure_ascii=False)
        user += "\n/no_think"  # Qwen3: сразу ответ, без рассуждений
    return body | {"messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}


def _parse(content: str, schema: type[T]) -> T:
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL)
    return schema.model_validate_json(content[content.index("{"):content.rindex("}") + 1])


async def ask(system: str, user: str, schema: type[T], *, max_tokens: int = 900,
              transport: httpx.AsyncBaseTransport | None = None) -> T:
    async with httpx.AsyncClient(timeout=TIMEOUT, transport=transport) as http:
        for provider in providers():
            for attempt in range(2):
                try:
                    response = await http.post(f"{provider.url}/chat/completions", headers={"Authorization": f"Bearer {provider.key}"},
                                               json=_body(provider, system, user, schema, max_tokens))
                    if response.status_code == 429 and not attempt:
                        wait = float(response.headers.get("retry-after", MAX_WAIT + 1))
                        if wait <= MAX_WAIT:
                            await asyncio.sleep(wait)
                            continue
                    response.raise_for_status()
                    return _parse(response.json()["choices"][0]["message"]["content"], schema)
                except httpx.HTTPStatusError as error:
                    logger.warning("%s answered %s", provider.name, error.response.status_code)
                    break
                except httpx.HTTPError as error:
                    logger.warning("%s is unavailable: %s", provider.name, type(error).__name__)
                    break
                except (ValidationError, ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
                    logger.warning("%s returned an unusable answer: %s", provider.name, type(error).__name__)
    raise LLMError("No provider answered")
