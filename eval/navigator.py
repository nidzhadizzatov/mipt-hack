"""Проверка навигатора на вопросах студентов.

python -m eval.navigator          — только поиск материалов, без сети
python -m eval.navigator --live   — настоящие ответы Qwen: 12 запросов из дневного лимита, около 5 минут

Вопросы и правильные источники размечены вручную по каталогу и постам до 23.12.2026.
"""

import asyncio
import datetime as dt
import sys

from dotenv import load_dotenv

from llm import navigator
from llm.client import LLMError
from llm.knowledge import POSTS, Knowledge

TODAY = dt.date(2026, 12, 23)
PAUSE = 25  # бесплатный лимит — 8000 токенов в минуту

# Вопрос, подходящие источники. Пусто — ответа в материалах нет, вопрос должен уйти сотруднику.
CASES: list[tuple[str, set[str]]] = [
    ("Когда был последний пицца-питч?", {"post:1967", "post:1969"}),
    ("Какие кейсы в чемпионате Физтех.Решение?", {"post:1968", "program:fiztekh-solution"}),
    ("Сколько денег дают в конкурсе Студенческий стартап?", {"post:1856", "post:1900", "post:1914"}),
    ("До какого числа принимали заявки на Студенческий стартап?", {"post:1856"}),
    ("Как прошёл демо-день акселератора Физтех.Идея+?", {"post:1965", "post:1953", "post:1929"}),
    ("Какое место у МФТИ в рейтинге университетских стартапов?", {"post:1951"}),
    ("Участие в акселераторе платное?", {"program:fiztekh-idea"}),
    ("Можно участвовать в акселераторе, если я из другого вуза?", {"program:fiztekh-idea"}),
    ("Помогаете ли вы с заявкой на УМНИК?", {"program:grant-support"}),
    ("Сколько стоит обучение в Школе трекеров?", set()),
    ("Дадут ли мне место в общежитии МФТИ?", set()),
    ("Какая погода будет завтра?", set()),
]

# Только для поиска: своими словами, как спросил бы студент. Модель на них не проверяем, чтобы не тратить лимит.
SEARCH_CASES: list[tuple[str, set[str]]] = [
    ("Можно ли защитить стартап вместо диплома?", {"post:1810", "post:1901"}),
    ("Как посчитать, выгоден ли мне один клиент?", {"post:1906", "post:1858"}),
    ("Где искать сооснователя или партнёра?", {"post:1884"}),
    ("Посоветуйте книги про предпринимательство", {"post:1916"}),
    ("Как выступить с презентацией за несколько минут?", {"post:1938"}),
    ("Есть ли курс про патенты и защиту разработки?", {"post:1845", "post:1830"}),
    ("Как понять, нужна ли людям моя идея, пока не потратил деньги?", {"post:1868", "post:1854"}),
    ("Кто победил в игровом треке акселератора?", {"post:1929"}),
    ("Что было на финале Unicorn Case Study?", {"post:1894", "post:1890", "post:1877"}),
    ("Будет ли конференция по фотонике?", {"post:1805"}),
    ("Есть ли обучение для трекеров?", {"post:1833", "post:1843"}),
    ("Хакатон про искусственный интеллект для университета", {"post:1867"}),
    ("Кейс-чемпионат по биотехнологиям", {"post:1899"}),
    ("Где можно познакомиться с предпринимателями на ужине?", {"post:1937", "post:1944"}),
    ("Сколько команд пришло в осенний набор акселератора?", {"post:1791"}),
    ("Надо ли регистрировать устройство с радиопередатчиком?", {"post:1989", "post:1988"}),
    ("Что делать, если продукт никому не нужен?", {"post:1990", "post:1854"}),
    ("Как монетизировать игру?", {"post:1913"}),
    ("Когда пройдёт форум технологического предпринимательства?", {"post:1936", "post:1935"}),
]

# Написаны после выбора поиска и до замера: показывают, не подогнан ли он под вопросы выше.
CONTROL_CASES: list[tuple[str, set[str]]] = [
    ("Можно ли получить от ОСП деньги на проект?", {"post:1866"}),
    ("Когда была встреча с ректором?", {"post:1799", "post:1915"}),
    ("Есть ли клуб менторов?", {"post:1836"}),
    ("Кейс-чемпионат про медицину", {"post:1796", "post:1817"}),
    ("Чему стартапу поучиться у Duolingo?", {"post:1837"}),
    ("Что будет на СберФесте?", {"post:1807"}),
    ("Вебинар про метрики в играх", {"post:1853"}),
    ("Как сделать самопрезентацию?", {"post:1961"}),
    ("Кейсы про город от МГТС", {"post:1849"}),
    ("До какого числа регистрация на венчурный форум?", {"post:1952", "post:1905"}),
    ("Кто первый в России по числу стартапов?", {"post:1951"}),
    ("Программа с Альфа-Банком для вузов", {"post:1975"}),
    ("Как запустить спутник?", {"post:1949", "post:1804"}),
]


def check_search(knowledge: Knowledge, cases: list[tuple[str, set[str]]]) -> None:
    cases = [(q, s) for q, s in cases if any(i.startswith("post:") for i in s)]
    hits = 0
    for question, sources in cases:
        found = [d.id for d in knowledge.search(question, TODAY) if d.date]
        ok = bool(sources & {i.split("-")[0] for i in found})  # дайджест разбит на части
        hits += ok
        if not ok:
            print("НЕТ", question, found)
    print(f"Нужный пост среди первых {POSTS}: {hits} из {len(cases)}, {hits / len(cases):.2f}\n")


async def check_answers() -> None:
    navigator.today = lambda: TODAY
    right = 0
    for number, (question, sources) in enumerate(CASES):
        if number:
            await asyncio.sleep(PAUSE)
        try:
            answer = await navigator.answer(question, None)
        except LLMError:
            print("СБОЙ", question)
            continue
        urls = {str(d.source.url) for d in (*navigator.knowledge.programs, *navigator.knowledge.posts) if d.id in sources}
        given = {str(s.url) for s in answer.sources} if answer.confidence >= 0.6 else set()
        ok = bool(urls & given) if sources else not given
        right += ok
        print("да " if ok else "НЕТ", question, "->", answer.text if given else "сотруднику", "\n")
    print(f"Верно: {right} из {len(CASES)}")


if __name__ == "__main__":
    load_dotenv()
    if "--live" in sys.argv:
        asyncio.run(check_answers())
    else:
        for name, cases in (("Основные вопросы", [*CASES, *SEARCH_CASES]), ("Контрольные вопросы", CONTROL_CASES)):
            print(name)
            check_search(Knowledge(), cases)
