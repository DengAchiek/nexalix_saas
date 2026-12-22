FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt ./requirements.txt
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY --chown=10001:10001 . .
RUN mkdir -p /app/staticfiles /app/media \
    && chmod +x /app/scripts/container-entrypoint.sh \
    && chown -R 10001:10001 /app

USER 10001:10001
EXPOSE 8000

ENTRYPOINT ["/app/scripts/container-entrypoint.sh"]
