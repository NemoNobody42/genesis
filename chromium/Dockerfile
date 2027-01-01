# The browser agents use: Debian's own Chromium without a window. Building it anew brings its security updates.
FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends chromium-headless-shell fonts-liberation fonts-noto-color-emoji && rm -rf /var/lib/apt/lists/*
COPY start.py /start.py
USER 10001
ENV HOME=/tmp PYTHONDONTWRITEBYTECODE=1
CMD ["python","/start.py"]
