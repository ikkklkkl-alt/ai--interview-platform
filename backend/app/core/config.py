"""应用配置：基于 pydantic-settings，自动读取环境变量与 .env 文件。"""
from __future__ import annotations
from functools import lru_cache
from urllib.parse import urlsplit, urlunsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ===== 应用 =====
    APP_NAME: str = "AI 模拟面试平台"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False
    SECRET_KEY: str = Field(default="", repr=False)
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24

    # ===== 数据库 / 缓存 / 任务队列 =====
    DATABASE_URL: str = Field(default="", repr=False)
    POSTGRES_HOST: str = ""
    POSTGRES_USER: str = "interview"
    POSTGRES_PASSWORD: str = Field(default="", repr=False)
    POSTGRES_DB: str = "interview"
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = ""
    CELERY_RESULT_BACKEND: str = ""

    # ===== DeepSeek（OpenAI 兼容协议，经 LangChain OpenAI 调用）=====
    DEEPSEEK_API_KEY: str = ""
    DEEPSEEK_BASE_URL: str = "https://api.deepseek.com/v1"
    DEEPSEEK_MODEL: str = "deepseek-chat"
    AI_TEMPERATURE: float = 0.7
    AI_MAX_TOKENS: int = 4096

    # ===== DashScope Embedding（通义千问向量模型）=====
    DASHSCOPE_API_KEY: str = ""
    EMBEDDING_MODEL: str = "text-embedding-v3"
    EMBEDDING_DIMENSION: int = 1024  # 必须与数据库迁移中的向量维度保持一致

    # ===== Mock 模式：未配置任何 API Key 时置为 true，可用模拟 AI 跑通完整链路 =====
    AI_MOCK_MODE: bool = False

    # ===== 文件上传 =====
    UPLOAD_DIR: str = "./uploads"
    MAX_UPLOAD_SIZE_MB: int = 10
    RESUME_TEXT_MAX_CHARS: int = 15000

    # ===== CORS =====
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:8080,http://localhost:3000"

    @model_validator(mode="after")
    def configure_database_url(self) -> Settings:
        if not self.DATABASE_URL:
            self.DATABASE_URL = URL.create(
                "postgresql+asyncpg",
                username=self.POSTGRES_USER if self.POSTGRES_HOST else None,
                password=self.POSTGRES_PASSWORD if self.POSTGRES_HOST else None,
                host=self.POSTGRES_HOST or "localhost",
                port=5432,
                database=self.POSTGRES_DB,
            ).render_as_string(hide_password=False)
        return self

    def require_jwt_signing_key(self) -> str:
        if self.SECRET_KEY.strip() in {
            "", "please-change-me-in-production", "please-change-me-to-a-long-random-string",
        }:
            raise RuntimeError("请为 SECRET_KEY 设置独立的随机密钥，可使用 openssl rand -hex 32 生成")
        return self.SECRET_KEY

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def celery_broker_url(self) -> str:
        return self.CELERY_BROKER_URL or f"{self._redis_base}/1"

    @property
    def celery_result_backend(self) -> str:
        return self.CELERY_RESULT_BACKEND or f"{self._redis_base}/2"

    @property
    def _redis_base(self) -> str:
        """REDIS_URL 的 host:port 部分（去除 /db 编号），用于派生 Celery 的 broker/backend。"""
        parts = urlsplit(self.REDIS_URL)
        return urlunsplit((parts.scheme, parts.netloc, "", "", ""))


@lru_cache
def get_settings() -> Settings:
    return Settings()
