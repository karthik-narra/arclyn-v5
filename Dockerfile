FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 CODEGRAPH_STORAGE=/var/lib/codegraph
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 codegraph \
    && install -d -m 700 -o codegraph /var/lib/codegraph
COPY requirements*.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt -r requirements-languages.txt
COPY scripts/browser_runtime.py ./scripts/
RUN python scripts/browser_runtime.py
ENV ARCLYN_BROWSER_AI=distilbert
COPY backend/ ./backend/
COPY frontend/ ./frontend/
COPY artifacts/evaluations/ ./artifacts/evaluations/
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=20s --timeout=4s --start-period=10s --retries=3 CMD ["python","-c","import urllib.request as u; u.urlopen('http://127.0.0.1:8000/ready',timeout=2).read()"]
CMD ["python","-m","uvicorn","backend.app.main:app","--host","0.0.0.0","--port","8000","--workers","1","--limit-concurrency","48","--timeout-keep-alive","5","--no-access-log","--no-proxy-headers"]
