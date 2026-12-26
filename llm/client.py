"""Доступ к нейросетям через бесплатные облачные сервисы. Не ответила первая — пробуем следующую.

Главная — Qwen. Бесплатный лимит — 2–3 вопроса в минуту, поэтому рядом запасные модели: у каждой лимит свой.

Тексты запросов и ответов не пишем ни в логи, ни в исключения: там могут быть идеи студентов.
"""

import asyncio
import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)
logger = logging.getLogger(__name__)
TIMEOUT = httpx.Timeout(20, connect=6)  # через VPN соединение открывается до 5 секунд
MAX_WAIT = 6  # дольше ждать лимит не заставляем
LONGEST_REST = 600
OFFLINE = 12  # столько секунд не стучимся в сервис, с которым нет связи
PING = 40  # соединение держим открытым: новое через VPN открывается долго или не открывается вовсе
_resting: dict[str, float] = {}  # модель или адрес сервиса: до какого момента их не трогаем
_http: tuple[asyncio.AbstractEventLoop, httpx.AsyncClient] | None = None


GROQ = "https://api.groq.com/openai/v1"


class LLMError(Exception):
    """Ни один сервис не дал пригодного ответа."""


@dataclass(frozen=True)
class Provider:
    name: str
    url: str
    key: str = field(repr=False)
    model: str
    strict: bool  # сервис сам следит, чтобы ответ соответствовал схеме
    thinks: bool = False  # рассуждает перед ответом, и рассуждения тоже тратят max_tokens
    weak: bool = False  # путает условия программ: спрашиваем, только если больше некого


def providers() -> list[Provider]:
    env = lambda name, default="": os.getenv(name, "").strip() or default  # noqa: E731
    found = []
    if key := env("LLM_API_KEY"):
        url, backup = env("LLM_BASE_URL", GROQ), env("LLM_BACKUP_MODEL", "openai/gpt-oss-120b,openai/gpt-oss-20b")
        found.append(Provider("Groq", url, key, env("LLM_MODEL", "qwen/qwen3.8-27b"), True))
        if url == GROQ and backup != "off":
            found += [Provider("Groq", url, key, model.strip(), True, thinks=True, weak="20b" in model) for model in backup.split(",")]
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
    body = {"model": provider.model, "temperature": 0.2, "max_tokens": max_tokens + 300 * provider.thinks}
    if provider.thinks:  # без напоминания отвечает простым текстом, и Groq бракует ответ
        system += "\n\nВерни только JSON-объект с полями: " + ", ".join(schema.model_fields) + "."
    if provider.strict:
        body |= {"reasoning_effort": "low" if provider.thinks else "none", "response_format": {
            "type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": strict_schema(schema)}}}
    else:
        system += "\n\nОтветь только JSON по этой схеме, без пояснений:\n" + json.dumps(strict_schema(schema), ensure_ascii=False)
        user += "\n/no_think"  # Qwen3: сразу ответ, без рассуждений
    return body | {"messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}


def _parse(content: str, schema: type[T]) -> T:
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL)
    return schema.model_validate_json(content[content.index("{"):content.rindex("}") + 1])


def _client() -> httpx.AsyncClient:
    global _http
    loop = asyncio.get_running_loop()
    if not _http or _http[0] is not loop:
        _http = loop, httpx.AsyncClient(timeout=TIMEOUT, limits=httpx.Limits(keepalive_expiry=PING * 3))
    return _http[1]


def _rest(what: str, seconds: float) -> float:
    _resting[what] = time.monotonic() + min(seconds, LONGEST_REST)
    return seconds


def _left(what: str) -> float:
    return max(0.0, _resting.get(what, 0) - time.monotonic())


async def stay_connected() -> None:
    """Держит соединение с Groq и заранее замечает обрыв: тогда студент не ждёт, а сразу получает запасной ответ."""
    while found := providers():
        try:
            await _client().get(f"{found[0].url}/models", headers={"Authorization": f"Bearer {found[0].key}"})
            _resting.pop(found[0].url, None)
            pause = PING
        except httpx.HTTPError:
            pause = _rest(found[0].url, OFFLINE)
        await asyncio.sleep(pause)


def _code(response: httpx.Response) -> str:
    """Только код ошибки: в её описании может быть текст студента."""
    try:
        return str(response.json()["error"]["code"])[:40]
    except (ValueError, KeyError, TypeError):
        return ""


async def _once(http: httpx.AsyncClient, provider: Provider, body: dict, schema: type[T]) -> T | float | None:
    """Ответ, либо через сколько секунд освободится лимит, либо None — от этой модели толку нет."""
    for attempt in range(2):
        try:
            response = await http.post(f"{provider.url}/chat/completions", headers={"Authorization": f"Bearer {provider.key}"}, json=body)
            if response.status_code == 429:
                logger.info("%s is out of the limit", provider.model)
                return _rest(provider.model, float(response.headers.get("retry-after", MAX_WAIT + 1)))
            response.raise_for_status()
            return _parse(response.json()["choices"][0]["message"]["content"], schema)
        except httpx.HTTPStatusError as error:
            logger.warning("%s answered %s %s", provider.model, error.response.status_code, _code(error.response))
            return None
        except (httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError) as error:  # старое соединение закрылось: пробуем новое
            logger.warning("%s dropped the connection: %s", provider.name, type(error).__name__)
        except httpx.HTTPError as error:
            logger.warning("%s is unavailable: %s", provider.name, type(error).__name__)
            _rest(provider.url, OFFLINE)
            return None
        except (ValidationError, ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
            logger.warning("%s returned an unusable answer: %s", provider.name, type(error).__name__)
    return None


async def ask(system: str, user: str, schema: type[T], *, max_tokens: int = 900, weak: bool = True,
              transport: httpx.AsyncBaseTransport | None = None) -> T:
    http = httpx.AsyncClient(timeout=TIMEOUT, transport=transport) if transport else _client()
    for last in (False, True):
        waits = []
        for provider in providers():
            if _left(provider.url) or provider.weak and not weak:
                continue
            if wait := _left(provider.model):
                waits.append(wait)
                continue
            result = await _once(http, provider, _body(provider, system, user, schema, max_tokens), schema)
            if isinstance(result, BaseModel):
                return result
            if result is not None:
                waits.append(result)
        if last or not waits or min(waits) > MAX_WAIT:
            break
        await asyncio.sleep(min(waits))
    raise LLMError("No provider answered")
