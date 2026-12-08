FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock
RUN useradd --uid 10001 --create-home app
COPY app ./app
COPY tests ./tests
COPY deploy/schema.sql ./tests/schema.sql
COPY deploy/migrate.sql ./tests/migrate.sql
USER app
CMD ["python", "-m", "app.runner"]
