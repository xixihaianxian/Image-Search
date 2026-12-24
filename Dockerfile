ARG PYTHON_IMAGE=python:3.11-slim-bookworm
FROM ${PYTHON_IMAGE}

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    IMAGESEARCH_DEVICE=cpu \
    IMAGESEARCH_DB_PATH=/app/data/image_search.db

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu \
        torch==2.11.0+cpu torchvision==0.26.0+cpu \
    && pip install --no-cache-dir -r requirements.txt \
    && pip check

COPY main.py ./
COPY config/ ./config/
COPY crud/ ./crud/
COPY database/ ./database/
COPY model/ ./model/
COPY routers/ ./routers/
COPY schema/ ./schema/
COPY static/ ./static/
COPY utils/ ./utils/
RUN mkdir -p upload vector module gallery data

EXPOSE 8000
CMD ["sh", "-c", "python database/init_db.py && exec uvicorn main:app --host 0.0.0.0 --port 8000"]
