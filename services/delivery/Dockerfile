# Build từ thư mục gốc repo (cần curriculum/tools/notify.py để dùng lại logic chọn người nhận):
#   docker build -f services/delivery/Dockerfile .
FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 CURRICULUM_TOOLS=/app/curriculum_tools
COPY services/delivery/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY curriculum/tools/notify.py curriculum/tools/diff.py ./curriculum_tools/
COPY services/delivery/app ./app
RUN useradd --create-home appuser
USER appuser
EXPOSE 8080
# Cùng một image cho API, relay và worker; compose đổi lệnh chạy.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers"]
