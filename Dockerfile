FROM python:3.12-slim
WORKDIR /app
# Reads receipts: tesseract for photos, poppler for PDFs
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr poppler-utils tzdata \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY static ./static
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
# Steward runs as this regular user, not root. 568 is the "apps" user on TrueNAS; Unraid sets
# PUID/PGID to 99/100. The entrypoint hands /app/data to PUID:PGID and drops root at start.
RUN groupadd --gid 568 steward \
    && useradd --uid 568 --gid 568 --home-dir /home/steward --create-home --shell /usr/sbin/nologin steward \
    && mkdir -p /app/data && chown 568:568 /app/data \
    && chmod 755 /usr/local/bin/docker-entrypoint.sh
ENV STEWARD_DATA_DIR=/app/data \
    STEWARD_EXPOSED=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PUID=568 \
    PGID=568
VOLUME /app/data
EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/healthz')"
ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
