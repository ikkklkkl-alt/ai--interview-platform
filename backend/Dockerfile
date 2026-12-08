# ===== 后端多阶段构建 =====
FROM python:3.11-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# 系统依赖（pypdf / python-docx 纯 Python，仅需 curl 用于健康检查）
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

RUN mkdir -p /app/uploads

EXPOSE 8000

# 启动：迁移 → 种子数据（幂等）→ API 服务
CMD ["sh", "-c", "alembic upgrade head && python scripts/seed_question_bank.py && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
