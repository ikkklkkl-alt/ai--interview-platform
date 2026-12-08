"""LLM 客户端统一封装：DeepSeek（OpenAI 兼容协议，经 LangChain OpenAI 调用）。

支持两种模式：
- 真实模式：DEEPSEEK_API_KEY 已配置，调用 DeepSeek API；
- Mock 模式：仅在 AI_MOCK_MODE=true 时返回模拟输出，不会静默代替真实模型。
"""
from __future__ import annotations
import json
import re
from functools import lru_cache
from typing import TypeVar

from pydantic import BaseModel

from app.core.config import get_settings
from app.ai.errors import AIConfigurationError

T = TypeVar("T", bound=BaseModel)


class LLMClient:
    """真实 DeepSeek 客户端。"""

    def __init__(self) -> None:
        settings = get_settings()
        if not settings.DEEPSEEK_API_KEY.strip():
            raise AIConfigurationError("llm_key_missing")
        from langchain_openai import ChatOpenAI  # 配置通过后再加载客户端
        kwargs = dict(
            model=settings.DEEPSEEK_MODEL,
            api_key=settings.DEEPSEEK_API_KEY,
            base_url=settings.DEEPSEEK_BASE_URL,
            temperature=settings.AI_TEMPERATURE,
            max_tokens=settings.AI_MAX_TOKENS,
            timeout=120,
            max_retries=2,
        )
        self._llm = ChatOpenAI(**kwargs)
        # DeepSeek JSON Output 模式：需要 response_format json_object
        self._llm_json = ChatOpenAI(
            **kwargs,
            model_kwargs={"response_format": {"type": "json_object"}},
        )

    def chat(self, system: str, user: str, *, json_mode: bool = False) -> str:
        from langchain_core.messages import HumanMessage, SystemMessage

        llm = self._llm_json if json_mode else self._llm
        resp = llm.invoke([SystemMessage(content=system), HumanMessage(content=user)])
        return str(resp.content)

    def chat_json(self, task: str, system: str, user: str, schema: type[T]) -> T:
        raw = self.chat(system, user, json_mode=True)
        return _parse_json(raw, schema)


def _extract_json_block(text: str) -> str:
    """从模型输出中截取首个 JSON 对象。"""
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError(f"模型未返回合法 JSON，原始输出：{text[:500]}")
    return text[start : end + 1]


def _parse_json(raw: str, schema: type[T]) -> T:
    text = raw.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.MULTILINE).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = json.loads(_extract_json_block(text))
    return schema.model_validate(data)


@lru_cache
def _build_client() -> object:
    if get_settings().AI_MOCK_MODE:
        from app.ai.mock_client import MockLLMClient

        return MockLLMClient()
    return LLMClient()


def get_llm_client() -> object:
    """返回统一的 LLM 客户端（真实或 Mock），二者接口一致。"""
    return _build_client()
