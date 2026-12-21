FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/app/data \
    CONFIG_DIR=/app/config

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY bot/ bot/
COPY config/ config/

# /app/data — SQLite и логи (том). Процесс работает от root, чтобы без лишней настройки
# писать в тома Docker и Railway (они монтируются с владельцем root).
RUN mkdir -p /app/data
VOLUME ["/app/data"]

CMD ["python", "-m", "bot.main"]
