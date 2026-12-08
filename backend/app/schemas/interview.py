"""面试相关 Schema。"""
from __future__ import annotations
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CreateInterviewIn(BaseModel):
    resume_id: int
    direction_code: str
    question_count: int = Field(default=6, ge=4, le=8)


class SubmitAnswerIn(BaseModel):
    question_id: int
    content: str = Field(min_length=1, max_length=10000)


    @field_validator("content", mode="before")
    @classmethod
    def strip_content(cls, value):
        return value.strip() if isinstance(value, str) else value


class AnswerOut(BaseModel):
    id: int
    question_id: int
    content: str
    score: Optional[float] = None
    feedback: Optional[str] = None
    suggested_answer: Optional[str] = None
    evaluation: Optional[dict[str, Any]] = None
    status: str
    answered_at: datetime

    model_config = ConfigDict(from_attributes=True)


class FollowUpOut(BaseModel):
    id: int
    question_id: int
    content: str
    target: str
    status: str
    answer_content: Optional[str] = None
    score: Optional[float] = None
    feedback: Optional[str] = None
    suggested_answer: Optional[str] = None
    evaluation: Optional[dict[str, Any]] = None
    model_config = ConfigDict(from_attributes=True)


class FollowUpAnswerIn(BaseModel):
    content: str = Field(min_length=1, max_length=10000)

    @field_validator("content", mode="before")
    @classmethod
    def strip_content(cls, value):
        return value.strip() if isinstance(value, str) else value


class QuestionOut(BaseModel):
    id: int
    order_index: int
    category: str
    difficulty: str
    content: str
    # 防作弊：未作答前由服务端置空
    reference_answer: str = ""
    expected_points: list[Any] = []
    answer: Optional[AnswerOut] = None
    resume_evidence: list[str] = Field(default_factory=list)
    follow_up: Optional[FollowUpOut] = None

    model_config = ConfigDict(from_attributes=True)


class SessionOut(BaseModel):
    id: int
    resume_id: int
    direction_code: str
    direction_name: str
    question_count: int
    status: str
    report_status: str
    overall_score: Optional[float] = None
    started_at: datetime
    completed_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class SessionDetailOut(SessionOut):
    questions: list[QuestionOut] = []


class AnswerSubmitOut(BaseModel):
    question_id: int
    status: str


class CompleteOut(BaseModel):
    report_status: str


class ReportOut(BaseModel):
    session_id: int
    overall_score: float
    dimension_scores: dict[str, Optional[float]] = {}
    summary: str
    strengths: list[Any] = []
    improvements: list[Any] = []
    action_plan: list[Any] = []
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ReportStatusOut(BaseModel):
    status: str
    error: Optional[str] = None
    report: Optional[ReportOut] = None
