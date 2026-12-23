"""Подключение модулей ML-команды: синхронные и асинхронные функции, проверка ответа по контракту."""

import asyncio
import importlib
import inspect

from pydantic import TypeAdapter


class MLModule:
    def __init__(self, path: str, demo_impl: object, functions: tuple[str, ...]) -> None:
        self.demo = not path
        self.impl = importlib.import_module(path) if path else demo_impl
        for name in functions:
            if not callable(getattr(self.impl, name, None)):
                raise ValueError(f"{path or 'demo'} must expose {name}()")

    async def call(self, name: str, schema, *args):
        fn = getattr(self.impl, name)
        # Синхронную модель уводим в поток, чтобы она не блокировала остальных пользователей.
        result = fn(*args) if inspect.iscoroutinefunction(fn) else await asyncio.to_thread(fn, *args)
        if inspect.isawaitable(result):
            result = await result
        return TypeAdapter(schema).validate_python(result, from_attributes=True)
