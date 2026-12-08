"""面试会话、题目、作答与报告模型。"""
from __future__ import annotations
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.enums import AnswerStatus, InterviewStatus, ReportStatus


class InterviewSession(Base):
    """一次模拟面试会话。"""

    __tablename__ = "interview_sessions"
    __table_args__ = (UniqueConstraint("user_id", "request_key", name="uq_interview_request"),)

    request_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    resume_id: Mapped[int] = mapped_column(
        ForeignKey("resumes.id", ondelete="CASCADE"), index=True, nullable=False
    )
    direction_code: Mapped[str] = mapped_column(String(32), nullable=False)
    direction_name: Mapped[str] = mapped_column(String(64), nullable=False)
    question_count: Mapped[int] = mapped_column(Integer, default=6, nullable=False)
    resume_snapshot: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB, nullable=True)

    status: Mapped[str] = mapped_column(
        String(16), default=InterviewStatus.GENERATING, nullable=False
    )
    report_status: Mapped[str] = mapped_column(
        String(16), default=ReportStatus.NONE, nullable=False
    )
    overall_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    resume: Mapped["Resume"] = relationship(back_populates="interviews")
    questions: Mapped[list["InterviewQuestion"]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="InterviewQuestion.order_index",
    )
    report: Mapped[Optional["InterviewReport"]] = relationship(
        back_populates="session", cascade="all, delete-orphan", uselist=False
    )


class InterviewQuestion(Base):
    """由出题 Agent（题库 RAG + LLM）生成的面试题。"""

    __tablename__ = "interview_questions"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(
        ForeignKey("interview_sessions.id", ondelete="CASCADE"), index=True, nullable=False
    )
    order_index: Mapped[int] = mapped_column(Integer, nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    difficulty: Mapped[str] = mapped_column(String(8), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    reference_answer: Mapped[str] = mapped_column(Text, default="", nullable=False)
    expected_points: Mapped[list[Any]] = mapped_column(JSONB, default=list, nullable=False)
    resume_evidence: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)

    session: Mapped["InterviewSession"] = relationship(back_populates="questions")
    answer: Mapped[Optional["InterviewAnswer"]] = relationship(
        back_populates="question", cascade="all, delete-orphan", uselist=False
    )
    follow_up: Mapped[Optional["InterviewFollowUp"]] = relationship(
        back_populates="question", cascade="all, delete-orphan", uselist=False
    )


class InterviewAnswer(Base):
    """候选人对某道题的回答及 AI 评分反馈。"""

    __tablename__ = "interview_answers"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    question_id: Mapped[int] = mapped_column(
        ForeignKey("interview_questions.id", ondelete="CASCADE"), unique=True, index=True, nullable=False
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    feedback: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    suggested_answer: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    evaluation: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(
        String(16), default=AnswerStatus.PROCESSING, nullable=False
    )
    answered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    question: Mapped["InterviewQuestion"] = relationship(back_populates="answer")


class InterviewFollowUp(Base):
    """原题最多一次的可选追问练习；其得分不进入面试总分。"""
    __tablename__ = "interview_follow_ups"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    question_id: Mapped[int] = mapped_column(
        ForeignKey("interview_questions.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    target: Mapped[str] = mapped_column(Text, nullable=False)
    expected_points: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="ready", nullable=False)
    answer_content: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    feedback: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    suggested_answer: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    evaluation: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    question: Mapped["InterviewQuestion"] = relationship(back_populates="follow_up")


class InterviewReport(Base):
    """面试结束后的评分报告与改进建议。"""

    __tablename__ = "interview_reports"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(
        ForeignKey("interview_sessions.id", ondelete="CASCADE"), unique=True, index=True, nullable=False
    )
    overall_score: Mapped[float] = mapped_column(Float, nullable=False)
    dimension_scores: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    strengths: Mapped[list[Any]] = mapped_column(JSONB, default=list, nullable=False)
    improvements: Mapped[list[Any]] = mapped_column(JSONB, default=list, nullable=False)
    action_plan: Mapped[list[Any]] = mapped_column(JSONB, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    session: Mapped["InterviewSession"] = relationship(back_populates="report")
