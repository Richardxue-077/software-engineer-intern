FROM python:3.12-slim

WORKDIR /srv

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY q1_api/app ./q1_api/app
COPY data ./data

ENV PYTHONPATH=/srv/q1_api \
    PYTHONUNBUFFERED=1 \
    DATABASE_PATH=/data/app.db

RUN mkdir -p /data

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
