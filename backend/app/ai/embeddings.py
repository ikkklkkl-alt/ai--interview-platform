"""Embedding 客户端：DashScope（通义千问向量模型）+ Mock 特征哈希降级。"""
from __future__ import annotations
import hashlib
import math
from functools import lru_cache
from typing import Protocol

from app.core.config import get_settings
from app.ai.errors import AIConfigurationError


class EmbeddingClientBase(Protocol):
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class DashScopeEmbeddingClient:
    """阿里云 DashScope text-embedding 系列模型。"""

    def __init__(self) -> None:
        settings = get_settings()
        self._api_key = settings.DASHSCOPE_API_KEY
        self._model = settings.EMBEDDING_MODEL
        self._dimension = settings.EMBEDDING_DIMENSION
        if not self._api_key.strip():
            raise AIConfigurationError("embedding_key_missing")

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        from dashscope import TextEmbedding  # 延迟导入

        results: list[list[float]] = []
        batch_size = 10
        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            resp = TextEmbedding.call(
                model=self._model,
                input=batch,
                dimension=self._dimension,
                api_key=self._api_key,
            )
            if resp.status_code != 200:
                raise RuntimeError(f"DashScope Embedding 调用失败：{resp.code} {resp.message}")
            for item in resp.output["embeddings"]:
                results.append(list(item["embedding"]))
        return results

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


class MockEmbeddingClient:
    """特征哈希向量：共享字符二元组（bigram）的文本在余弦空间上更接近。"""

    def __init__(self) -> None:
        self._dim = get_settings().EMBEDDING_DIMENSION

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self._dim
        if not text:
            return vec
        for i in range(len(text) - 1):
            h = int(hashlib.md5(text[i : i + 2].encode("utf-8")).hexdigest(), 16) % self._dim
            vec[h] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed_one(text)


@lru_cache
def get_embedding_client() -> EmbeddingClientBase:
    if get_settings().AI_MOCK_MODE:
        return MockEmbeddingClient()
    return DashScopeEmbeddingClient()
