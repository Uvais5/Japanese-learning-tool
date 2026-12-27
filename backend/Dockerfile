FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ASR_ENGINE=groq

WORKDIR /app

# Install ffmpeg + Node.js (required by yt-dlp for YouTube JS challenge solving)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    nodejs \
    && rm -rf /var/lib/apt/lists/*

COPY requirements-cloud.txt .
RUN pip install --no-cache-dir -r requirements-cloud.txt

COPY app ./app
COPY scripts ./scripts

# Build offline JMdict SQLite database during image build and remove raw archive
RUN python scripts/build_jmdict_db.py && rm -f models/JMdict_e.gz

EXPOSE 8000

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
