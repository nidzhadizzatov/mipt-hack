"""Проверенные факты по программам: дополняют материалы для модели, а без неё отвечают сами.

Факты взяты из каталога и постов канала, номера постов указаны рядом. Понимаем опечатки («пиццапутч»)
и продолжение разговора: «а в пицца-питче?» после вопроса о вузах — это тоже вопрос о вузах.
"""

import datetime as dt
import json
import re
from collections.abc import Iterable, Sequence
from difflib import SequenceMatcher
from pathlib import Path

from core.catalog import load_programs
from core.channel import post_url, saved_posts
from core.models import Answer, Source
from core.search import terms
from core.store import ChannelPost

DATA = json.loads((Path(__file__).resolve().parents[1] / "data" / "facts.json").read_text("utf-8"))
UPDATED = dt.date.fromisoformat(DATA["updated"])
FACTS: dict[str, dict] = {i: item["facts"] for i, item in DATA["programs"].items()}
LABELS = {"what": "Что это", "who": "Кому", "cost": "Цена", "when": "Набор и даты", "how": "Как попасть",
          "format": "Где и как проходит", "team": "Команда", "get": "Что даёт"}
_SOURCES = {p.id: p.source for p in load_programs()}
_OFFICE = Source(title="Сайт ОСП", url="https://inc.mipt.ru/")
_POSTS = {p.id: Source(title=f"Пост ОСП от {p.date:%d.%m.%Y}", url=post_url(p.id)) for p in saved_posts()}
ADVICE_NOTE = "Это общий совет, а не условия ОСП."
SIMILAR = 0.8  # «пиццапутч» и «пиццапитч» совпадают на 0,89
SHORT = 5  # в продолжении разговора слов обычно не больше

_DENIAL = re.compile(r"\bне (?!сказан|указан|уточн|упомин|объявл|наш|описан|говор|нужн|обязат|знаю|могу|подскаж)\w+", re.IGNORECASE)

# Порядок важен: «сколько стоит участие» — о цене, хотя «участие» есть и в вопросах «кому можно».
_ASPECTS = [(name, re.compile(pattern)) for name, pattern in (
    ("contact", r"контакт|почт[аыу]\b|e-?mail|телефон|связаться|находит|адрес офис"),
    ("cost", r"платн|стоит|стоимост|\bцен[аыу]|плат[аяеи]|заплат"),
    ("start", r"куда (мне|пойти|идти|обрат|нести)|с чего (мне )?нач|(есть|меня) (\w+ )?иде|что делать дальше|посовет"),
    ("team", r"команд|\bодин\b|\bодна\b|одному|одной|соло|сооснов"),
    ("get", r"что да[юеё]т|что получ|приз|выигр|награ|польз|зачем|сколько ден|сумм|размер грант|миллион|сколько да[юе]т|плюс[ыа]"),
    ("when", r"когда|\bдат[аыу]|срок|набор|ближайш|следующ|дедлайн|до какого|открыт|закрыт|успе[юе]|еще можно|можно еще"),
    ("how", r"как (мне |туда |можно )?(попас|пода|запис|зарег|участв|вступ|поступ)|заявк|регистрац|зарегистр|куда (пис|пода|обращ)"),
    ("format", r"\bгде\b|онлайн|очно|дистанц|адрес|формат|длится|сколько (по )?врем|проход[ия]т"),
    ("who", r"\bкто\b|\bкому\b|вуз|универ|институт|курс[еа]?\b|возьм|подойд|подход|участв|физтех[аи]?\b|мфти|аспирант|магистр"),
    ("what", r"что такое|что за|расскаж|подробн|что это|о ч[её]м|чем заним|какие (есть |у вас )?программ|что умее|что вы .*дела|чем помо"),
)]
# Слова, которые сами не задают тему. Осталось другое слово — вопрос не общий, и общий ответ не подойдёт.
_PLAIN = re.compile(r"^(участ|вуз|униве|инсти|студе|прогр|набор|курс|возьм|подат|подач|попас|запис|запиш|зарег|регис|заявк|беспл|платн|стоит|стоим|цен|"
                    r"кажд|люб|друг|разн|ваш|как[оаи]|каки|как|скол|ближа|следу|когда|дат|срок|откр|закр|сейч|сегод|команд|коман|одном|один|одн|людь|"
                    r"дают|дает|получ|приз|выигр|ден|деньг|зачем|польз|онлай|очн|адрес|форма|прохо|длитс|врем|нужн|обяза|физте|мфти|расск|подро|"
                    r"так|мфт|люд|вас|нас|еще|вооб|могут|може|перв|втор|трет|находи|конта|почт|связа|офис|осп|офис|делае|делат|помог|здес|там|туда|тут|просто|вообщ|хот|хоч|прийт|учусь|учит|учас|чем|заним|о|учаш|учащ|аспир|магис)")


def _plain(text: str) -> str:
    return re.sub(r"[^а-яa-z0-9]", "", text.lower().replace("ё", "е"))


def _mentions(text: str, name: str) -> bool:
    """Название с опечаткой, слитно или через дефис. Короткие слова узнаём только по началу."""
    key, words = _plain(name), re.findall(r"[а-яa-z0-9]+", text.lower().replace("ё", "е"))
    if len(key) < 8:
        return any(word.startswith(key) for word in words)
    joined = "".join(words)
    starts = [len("".join(words[:i])) for i in range(len(words))]
    return any(SequenceMatcher(None, joined[s:s + len(key)], key).ratio() >= SIMILAR for s in starts)


def programs_in(text: str) -> list[str]:
    """Программы, о которых говорит текст."""
    return [i for i, item in DATA["programs"].items() if any(_mentions(text, name) for name in item["names"])
            and not any(other in text.lower() for other in item.get("others", []))]


def _aspect(text: str) -> str | None:
    text = text.lower().replace("ё", "е")
    return next((name for name, pattern in _ASPECTS if pattern.search(text)), None)


def topic(question: str, talk: Sequence[tuple[str, str]] = ()) -> tuple[list[str], str | None]:
    """О каких программах вопрос и что о них хотят узнать, с учётом прошлых реплик."""
    programs, aspect = programs_in(question), _aspect(question)
    follows = len(question.split()) <= SHORT or re.match(r"(а|и|но)\s", question.lower())
    if talk and follows:
        if not programs:
            for before, answer in reversed(talk):
                if programs := programs_in(before) or (found if len(found := programs_in(answer)) == 1 else []):
                    break
        elif not aspect:
            aspect = next((found for before, _ in reversed(talk) if (found := _aspect(before))), None)
    return programs, aspect


def _answer(fact: dict, programs: Iterable[str]) -> Answer:
    sources = [_SOURCES[i] for i in programs] + [_POSTS[i] for i in fact.get("posts", [])[:2] if i in _POSTS]
    return Answer(text=fact["text"], sources=sources or [_OFFICE], confidence=0.9)


def settled(question: str) -> Answer | None:
    """Вопросы, где модель ошибалась или додумывала: отвечаем проверенным текстом сразу."""
    item = next((item for item in DATA["advice"] if item.get("first") and re.search(item["match"], question.lower())), None)
    return _answer(item, item["programs"]) if item else None


def reply(question: str, talk: Sequence[tuple[str, str]] = (), posts: Iterable[ChannelPost] = ()) -> Answer | None:
    """Ответ без модели. None — вопрос не из типовых, лучше честно показать выдержку или позвать сотрудника."""
    if known := settled(question):
        return known
    programs, aspect = topic(question, talk)
    if aspect == "contact":
        return _answer(DATA["general"]["contact"], [])
    if programs:
        program = programs[0]
        fresh = any(p.date > UPDATED and program in programs_in(p.text) for p in posts)
        if aspect in {"when", "how"} and fresh:
            return None  # после проверки фактов вышел новый анонс, ему и верим
        if not aspect and len(terms(question)) <= len(max(DATA["programs"][program]["names"], key=len).split()):
            aspect = "what"  # назвали только программу, например «Физтех.Идея?»
        if fact := FACTS[program].get(aspect):
            return _answer(fact, [program])
    for item in DATA["advice"]:
        if re.search(item["match"], question.lower()):
            return _answer(item if item.get("plain") else item | {"text": f"{item['text']}\n\n{ADVICE_NOTE}"}, item["programs"])
    if aspect == "start" or aspect and all(_PLAIN.match(word) for word in terms(question)):
        fact = DATA["general"][aspect]
        return _answer(fact, fact["programs"])
    return None


def wrong_price(text: str) -> bool:
    """«Бесплатно» о программе, про цену которой в материалах этого нет, или сразу обо всех программах."""
    free = [part for part in re.split(r"(?<=[.!?;])\s+", text) if re.search(r"бесплатн", part, re.IGNORECASE)]
    return any("бесплатн" not in FACTS[i]["cost"]["text"] for part in free for i in programs_in(part)) or any(
        re.search(r"программ\w* (осп|офиса)|(осп|офис\w*|все|наши) (\w+ )?программ", part, re.IGNORECASE) and not programs_in(part) for part in free)


def groundless(text: str, question: str, materials: str) -> bool:
    """«Офис не берёт долю», хотя о доле в материалах ни слова. Молчание материалов — это не «нет»."""
    unknown = set(terms(question)) - set(terms(materials))
    return any(_DENIAL.search(part) and unknown & set(terms(part)) for part in re.split(r"(?<=[.!?;])\s+", text))


def materials(question: str, talk: Sequence[tuple[str, str]] = ()) -> tuple[str, dict[str, Source]]:
    """Подробности для модели о программах из вопроса и посты, на которые она может сослаться."""
    programs, aspect = topic(question, talk)
    blocks, cited = [], []
    for program in programs[:2]:
        lines = [f"{LABELS[name]}: {fact['text']}" + "".join(f" [post:{i}]" for i in fact.get("posts", [])) for name, fact in FACTS[program].items()]
        blocks.append(f"[program:{program}] подробнее\n" + "\n".join(lines))
        cited += [i for fact in FACTS[program].values() for i in fact.get("posts", [])]
    if aspect and not programs:
        blocks.append("Коротко обо всех программах: " + DATA["general"][aspect]["text"])
    return "\n\n".join(blocks), {f"post:{i}": _POSTS[i] for i in cited if i in _POSTS}
