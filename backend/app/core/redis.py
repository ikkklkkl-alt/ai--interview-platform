"""Redis 客户端与 JSON 缓存工具（缓存故障不影响主流程）。"""
from __future__ import annotations
import json
from typing import Any, Optional

import redis.asyncio as aioredis

from app.core.config import get_settings

_redis: Optional[aioredis.Redis] = None


def get_redis() -> aioredis.Redis:
    global _redis
    if _redis is None:
        _redis = aioredis.from_url(get_settings().REDIS_URL, decode_responses=True)
    return _redis


async def cache_get_json(key: str) -> Optional[Any]:
    try:
        raw = await get_redis().get(key)
        return json.loads(raw) if raw else None
    except Exception:  # noqa: BLE001 缓存不可用不应阻断业务
        return None


async def cache_set_json(key: str, value: Any, ttl: int = 300) -> None:
    try:
        await get_redis().set(key, json.dumps(value, ensure_ascii=False), ex=ttl)
    except Exception:  # noqa: BLE001
        pass
