FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATA_DIR=/app/data \
    PORT=8000

WORKDIR /app

# 先装依赖，利用 Docker 层缓存
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# 复制应用代码（含 app/wsgi.py 这个 Gunicorn 入口）
COPY app ./app
COPY run.py ./

# 运行期状态目录（state.json），compose 中挂载命名卷
RUN mkdir -p /app/data && chmod 0777 /app/data

EXPOSE 8000

# 单 worker + 多线程：试配 token 保存在进程内存中，线程模型即可共享；
# 求解为 CPU 短任务（种子约 1–2ms，8 槽全量最坏约 0.4s），无需多 worker。
CMD ["gunicorn", "--worker-class", "gthread", "--workers", "1", "--threads", "8", "--bind", "0.0.0.0:8000", "--access-logfile", "-", "--error-logfile", "-", "app.wsgi:app"]
