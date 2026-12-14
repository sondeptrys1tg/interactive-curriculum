# Build từ thư mục gốc repo (cổng web dùng lại curriculum/tools để sửa YAML, kiểm tra và đánh giá tác động):
#   docker build -f services/portal/Dockerfile -t ic-portal .
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 CURRICULUM_TOOLS=/app/curriculum/tools
COPY services/portal/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY curriculum/tools ./curriculum/tools
COPY curriculum/schema ./curriculum/schema
# Hợp đồng Release API: phục vụ ở /v1/docs cho Dev đọc (ADR 0019)
COPY contracts/release-api.yaml ./contracts/release-api.yaml
COPY services/portal/app ./app
RUN useradd --create-home appuser && mkdir -p /data && chown appuser /data
USER appuser
VOLUME /data
EXPOSE 8090
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8090/healthz')"
CMD ["uvicorn", "app.main:get_app", "--factory", "--host", "0.0.0.0", "--port", "8090", "--proxy-headers"]
