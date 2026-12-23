# ИИ-ассистент ОСП МФТИ

Сайт и Telegram-бот для Офиса студенческого предпринимательства. Оба работают через один API:

`web/` и `bot/` → `backend/` → ML-модули

## Запуск

Нужны Python 3.11+ и Node.js. Команды для Windows, из корня проекта.

```
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
copy .env.example .env
cd web; npm install; cd ..
```

Дальше три терминала:

```
.venv\Scripts\python -m uvicorn backend.app:app --port 8000
cd web; npm run dev
.venv\Scripts\python -m bot
```

Сайт откроется на http://localhost:5173. Без ключей он работает в демо-режиме.

### Telegram-бот

1. Создайте бота у @BotFather, впишите в `.env` `BOT_TOKEN` и `BOT_USERNAME`.
2. Добавьте бота в служебный чат, отправьте там `/id`, впишите число в `STAFF_CHAT_ID`.
3. Перезапустите API и бота.

Чтобы проверить всё в одиночку, впишите в `STAFF_CHAT_ID` id своего личного чата с ботом.

| Кто | Команды |
|---|---|
| Студент | `/start`, меню, любой вопрос текстом |
| Эксперт | `/expert` |
| Сотрудник (в служебном чате) | `/admin`, `/experts`, `/simulate_post текст`, реплай на вопрос студента |

Тексты бота лежат в `bot/texts.py`.

## Как подключить ML-модуль

Модуль — обычный Python-файл с функциями из таблицы, синхронными или `async`. Путь к нему указывается в `.env`, код сайта и бота не меняется. Типы лежат в `core/models.py`, темы — в `core/taxonomy.py`.

| Модуль | Переменная | Функции |
|---|---|---|
| M1 | `APP_MODE=live`, `NAVIGATOR_MODULE` | `answer(question, profile) -> Answer`, `recommend(profile) -> list[ProgramMatch]` |
| M2 | `REMINDER_MODULE` | `classify(post) -> PostTags`, `extract_deadlines(post) -> list[Event]` |
| M3 | `REVIEWER_MODULE` | `review_idea(text) -> Review`, `review_pitch(pdf_bytes_or_text, target) -> PitchReview` |
| M4, M5 | `EXPERTS_MODULE` | `match_experts(task_text, profile) -> list[ExpertMatch]`, `extract_skills(text) -> list[tag]` |

Пока переменная пустая, работает заглушка из `core/demo.py`, и ответ помечен как демо.

Хранилище: `bot/store.py`. Сейчас данные лежат в памяти и пропадают при перезапуске бота. Для SQLite нужен класс с методами `Store`, он подставляется в `bot/__main__.py`.

## Проверка

```
.venv\Scripts\python -m pytest
cd web; npm run build
```
