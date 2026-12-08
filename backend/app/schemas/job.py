"""岗位方向与匹配结果 Schema。"""
from __future__ import annotations
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict


class DirectionOut(BaseModel):
    code: str
    name: str
    description: str
    keywords: list[Any] = []

    model_config = ConfigDict(from_attributes=True)


class MatchStartOut(BaseModel):
    resume_id: int
    status: str


class MatchItemOut(BaseModel):
    direction_code: str
    direction_name: str
    score: float
    reasons: list[Any] = []

    model_config = ConfigDict(from_attributes=True)


class MatchResultOut(BaseModel):
    resume_id: int
    status: str
    error: Optional[str] = None
    overall_analysis: Optional[str] = None
    matches: list[MatchItemOut] = []
