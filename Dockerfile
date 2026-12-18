FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/data

# Time zone data, so the TZ setting really works (otherwise dates fall back to UTC).
RUN apt-get update && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY moodle_overview.py notify.py get_token.py snapshot_tool.py setup.py morning.sh ./
# Files edited on Windows may have CRLF line endings, which break shell scripts.
RUN sed -i 's/\r$//' morning.sh && chmod +x morning.sh

# Settings, token and snapshot live in the mounted /data folder (HOME=/data).
VOLUME /data
CMD ["/app/morning.sh"]
