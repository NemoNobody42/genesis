FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY terminal_service.py .
USER 10002:10002
ENV PYTHONDONTWRITEBYTECODE=1
CMD ["python","-m","uvicorn","terminal_service:from_environment","--factory","--host","0.0.0.0","--port","8000","--no-access-log","--no-proxy-headers"]
