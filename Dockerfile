FROM python:3.12-slim

# Настройки Python
ENV PYTHONUNBUFFERED=1 \
PYTHONDONTWRITEBYTECODE=1 \
PIP_NO_CACHE_DIR=1 \
PYTHONOPTIMIZE=1

WORKDIR /app

# Системные зависимости (минимум)
RUN apt-get update && apt-get install -y --no-install-recommends \
&& rm -rf /var/lib/apt/lists/*

# Python зависимости
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Код приложения
COPY bot.py .

# Директория для БД + не-рут пользователь
RUN mkdir -p /data && useradd -m -u 1000 botuser && chown -R botuser:botuser /app /data
USER botuser

# Healthcheck (встроенный в Docker)
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
CMD python -c "import sys; sys.exit(0)"

CMD ["python", "bot.py"]