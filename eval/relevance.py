"""Помогает ли рекомендалка выбирать посты. Запуск: python -m eval.relevance

Посты настоящие (канал ОСП). Интересы шести условных читателей размечены вручную по заголовкам, это не живые
пользователи. Реакции берутся из старых постов, проверка идёт на новых. Интерес «Трекеры и ДПО» в отчёт не попал:
в новых постах таких нет.
"""

import json
import random
from collections.abc import Callable
from statistics import mean

from core import relevance as rel
from core.demo import DemoReminder
from core.models import Post

SPLIT = 1866  # id первого поста проверочной части (ноябрь 2026)
SEEDS = range(40)
READERS: dict[str, tuple[str, set[int]]] = {  # интерес: ближайшая тема подписки, id подходящих постов
    "Гранты и инвестиции": ("grants", {1856, 1866, 1900, 1905, 1914, 1928, 1952}),
    "Кейс-чемпионаты": ("case_championship", {1795, 1796, 1797, 1808, 1817, 1849, 1867, 1877, 1890, 1899, 1968}),
    "GameDev": ("gametech", {1847, 1848, 1853, 1864, 1873, 1878, 1891, 1913, 1929}),
    "Встречи с предпринимателями": ("networking", {1799, 1804, 1818, 1846, 1851, 1889, 1910, 1915, 1937, 1944}),
    "Советы основателям": ("accelerator", {1789, 1810, 1837, 1854, 1858, 1868, 1884, 1906, 1916, 1938, 1950, 1963, 1990}),
}


def load_posts() -> dict[int, str]:
    rows = map(json.loads, rel.CORPUS_PATH.read_text("utf-8").splitlines())
    # Дайджесты пересказывают все темы сразу, поэтому в проверку не входят.
    return {row["id"]: row["text"] for row in rows if "Это дайджест" not in row["text"][:40]}


def evaluate(answers: int, threshold: float, posts: dict[int, str], topics: dict[int, set[str]]) -> dict[str, float]:
    rel.SIMILAR_FROM = threshold
    model = rel.TextSimilarity(text for i, text in posts.items() if i < SPLIT)  # проверочные посты модель не видит
    vectors = {i: model.vector(text) for i, text in posts.items()}
    train, test = [i for i in posts if i < SPLIT], [i for i in posts if i >= SPLIT]
    similarity = {i: {j: model.cosine(vectors[i], vectors[j]) for j in train} for i in test}
    result: dict[str, list[float]] = {name: [] for name in ("topics@5", "profile@5", "precision", "recall", "lost", "hidden")}
    for topic, wanted in READERS.values():
        relevant = {i for i in test if i in wanted}
        for seed in SEEDS:
            rng = random.Random(seed)
            positive = sorted(wanted & set(train))
            liked = rng.sample(positive, min(answers, len(positive)))
            disliked = rng.sample([i for i in train if i not in wanted], answers)
            found = {i: rel.relevance(similarity[i], liked, disliked) for i in test}
            shuffled = rng.sample(test, len(test))

            def top5(key: Callable[[int], float]) -> float:
                return len(relevant & set(sorted(shuffled, key=key, reverse=True)[:5])) / min(5, len(relevant))

            result["topics@5"].append(top5(lambda i: topic in topics[i]))
            result["profile@5"].append(top5(lambda i: found[i].score))
            similar = {i for i in test if found[i].similar_to is not None}
            unwanted = {i for i in test if found[i].unwanted}
            if similar:
                result["precision"].append(len(similar & relevant) / len(similar))
            result["recall"].append(len(similar & relevant) / len(relevant))
            result["lost"].append(len(unwanted & relevant) / len(relevant))
            result["hidden"].append(len(unwanted - relevant) / len(set(test) - relevant))
    return {name: mean(values) if values else 0.0 for name, values in result.items()}


def main() -> None:
    chosen = rel.SIMILAR_FROM
    posts = load_posts()
    topics = {i: set(DemoReminder().classify(Post(text=text[:8000])).topics) for i, text in posts.items()}
    print(f"Постов: {len(posts)}, в проверке: {sum(i >= SPLIT for i in posts)}. Порог в коде: {chosen}\n")
    print("Реакций    Порог   Топ-5 темы  Топ-5 профиль  Точность похожих  Полнота  Скрыто нужных  Скрыто лишних")
    for answers in (1, 3):
        for threshold in (0.12, 0.15, 0.18, 0.21, 0.25):
            r = evaluate(answers, threshold, posts, topics)
            print(f"{answers} да/{answers} нет  {threshold:.2f}{r['topics@5']:13.2f}{r['profile@5']:15.2f}{r['precision']:18.2f}{r['recall']:9.2f}{r['lost']:15.2f}{r['hidden']:15.2f}")
    rel.SIMILAR_FROM = chosen


if __name__ == "__main__":
    main()
