FROM python:3.12-slim
WORKDIR /app
# Reads receipts: tesseract for photos, poppler for PDFs
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr poppler-utils tzdata \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY static ./static
ENV STEWARD_DATA_DIR=/app/data \
    STEWARD_EXPOSED=1 \
    PYTHONUNBUFFERED=1
VOLUME /app/data
EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/healthz')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
