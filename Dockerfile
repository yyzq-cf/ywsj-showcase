FROM python:3.11-slim

LABEL org.opencontainers.image.source="https://github.com/yyzq-cf/ywsj-showcase"
LABEL org.opencontainers.image.description="个人主页/作品展示墙 - 磁贴卡片墙 + VPS/社交/联系/关于我/TVBox 多页面 + 后台管理"

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/data \
    PORT=5200

ARG APP_VERSION=dev
ENV APP_VERSION=$APP_VERSION

WORKDIR /app

# 创建非root用户
RUN groupadd -r appgroup && useradd -r -g appgroup -m -d /home/appuser -s /bin/false appuser \
    && apt-get update \
    && apt-get install -y --no-install-recommends gosu \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN mkdir -p /data && chown -R appuser:appgroup /data /app

EXPOSE 5200

# gosu 降权启动
ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["gunicorn", "--bind", "0.0.0.0:5200", "--workers", "2", "--timeout", "120", "--access-logfile", "-", "--error-logfile", "-", "app:app"]