FROM node:22-alpine AS web
WORKDIR /web
COPY web/package*.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ backend/
COPY bot/ bot/
COPY core/ core/
COPY llm/ llm/
COPY data/programs.json data/faq.json data/channel_posts.jsonl data/
COPY data/synthetic/ data/synthetic/
COPY --from=web /web/dist web/dist
RUN useradd --create-home app && chown app data
USER app
# APP=backend.hosted запускает бота в том же процессе. PORT задаёт хостинг.
CMD ["sh", "-c", "exec uvicorn ${APP:-backend.app}:app --host 0.0.0.0 --port ${PORT:-8000}"]
