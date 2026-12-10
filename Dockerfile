FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_PYTHON_DOWNLOADS=never
WORKDIR /srv/guixu
RUN pip install --no-cache-dir uv
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
RUN useradd --create-home --uid 10001 guixu && mkdir data && chown guixu:guixu data
COPY app ./app
COPY scripts/create_user.py ./scripts/create_user.py
COPY docs/ecommerce-returns-fde-training.md ./docs/ecommerce-returns-fde-training.md
COPY config.yaml ./config.yaml
USER guixu
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s CMD [".venv/bin/python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"]
CMD [".venv/bin/python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
