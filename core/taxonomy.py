"""Единая таксономия тем для M1, M2, M4 и M5 (ТЗ, раздел «ML-компоненты»)."""

TOPICS: dict[str, str] = {
    "ai": "ИИ",
    "gametech": "GameTech",
    "energytech": "EnergyTech",
    "biotech": "BioTech",
    "fintech": "FinTech",
    "edtech": "EdTech",
    "grants": "Гранты",
    "accelerator": "Акселератор",
    "pizza_pitch": "Пицца-питч",
    "case_championship": "Кейс-чемпионат",
    "university_education": "Образование для вузов",
    "networking": "Нетворкинг",
}
INDUSTRIES = ("ai", "gametech", "energytech", "biotech", "fintech", "edtech")
_BY_LABEL = {label.lower(): key for key, label in TOPICS.items()}


def normalize_topic(value: str) -> str:
    """ML-модуль может вернуть и id, и русское название темы."""
    key = value.strip().lower()
    key = _BY_LABEL.get(key, key)
    if key not in TOPICS:
        raise ValueError(f"Unknown topic: {value}")
    return key
