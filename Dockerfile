# One image for the API, the worker, the bot and migrations: compose.yaml picks
# the command
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app

# Before the code, so that changing the code does not reinstall the dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Named one by one, so that a new file in the repository never gets in by accident.
# The files belong to root: the app can read them but not change them
COPY alembic.ini .
COPY migrations ./migrations
COPY app ./app

USER app

EXPOSE 8000

# 0.0.0.0 is inside the container; compose.yaml decides what the host can reach
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
