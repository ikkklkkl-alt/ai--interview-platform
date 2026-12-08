"""模型统一导出（保证关系映射全部注册）。"""
from __future__ import annotations
from app.models.ai_task import AITask
from app.models.interview import (
    InterviewAnswer,
    InterviewFollowUp,
    InterviewQuestion,
    InterviewReport,
    InterviewSession,
)
from app.models.job import JobDirection, JobMatchResult
from app.models.question_bank import QuestionBankItem
from app.models.resume import Resume
from app.models.user import User

__all__ = [
    "AITask",
    "User",
    "Resume",
    "JobDirection",
    "JobMatchResult",
    "InterviewSession",
    "InterviewQuestion",
    "InterviewAnswer",
    "InterviewFollowUp",
    "InterviewReport",
    "QuestionBankItem",
]
