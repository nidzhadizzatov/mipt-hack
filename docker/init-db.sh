#!/bin/sh
# Бот работает под отдельной ролью: она владеет только своей базой и не управляет сервером.
set -e
psql -v ON_ERROR_STOP=1 -v password="$APP_DB_PASSWORD" --username "$POSTGRES_USER" --dbname postgres <<'SQL'
CREATE ROLE osp_bot LOGIN PASSWORD :'password' NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE DATABASE osp OWNER osp_bot;
REVOKE CONNECT ON DATABASE osp FROM PUBLIC;
SQL
