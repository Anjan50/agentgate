# The scan API as one container. Built for Render's free plan, but runs anywhere Docker does.
#   docker build -t agentgate-api backend
#   docker run -p 10000:10000 -e GATE_API_KEY=change-me agentgate-api
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# The scanners read files that strangers wrote, so the process is not root.
RUN useradd --create-home --uid 1000 gate
WORKDIR /srv

# Dependencies first: this layer is reused until requirements.txt changes.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
RUN mkdir /srv/data && chown gate /srv/data
USER gate

# The host puts the container to sleep by itself, so the API's own shutdown timer stays off.
ENV GATE_DATA_DIR=/srv/data \
    GATE_IDLE_SHUTDOWN_MINUTES=0

EXPOSE 10000
# Render tells the container which port to use through $PORT.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000}"]
