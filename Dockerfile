# syntax=docker/dockerfile:1
# Dependencies are pinned in requirements.lock (pyproject.toml keeps the human-edited lower bounds).
FROM python:3.12-slim AS build
WORKDIR /src
COPY requirements.lock ./
RUN pip install --no-cache-dir --prefix=/install -r requirements.lock

FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
      tesseract-ocr tesseract-ocr-ben tesseract-ocr-eng libmagic1 poppler-utils \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 appuser \
    && mkdir -p /run/secrets-app /backups /var/lib/objects && chown appuser /run/secrets-app /backups /var/lib/objects
COPY --from=build /install /usr/local
WORKDIR /srv
ENV PYTHONPATH=/srv PYTHONDONTWRITEBYTECODE=1
COPY . .
# advisory suggester, trained on SYNTHETIC data only (docs/EVALUATION.md); a missing model means manual routing
RUN python scripts/train_suggester.py --out /srv/models > /dev/null
USER appuser
EXPOSE 8000
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
