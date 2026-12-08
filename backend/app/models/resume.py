"""简历模型：文件信息 + 解析状态 + 岗位匹配状态。"""
from __future__ import annotations
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.enums import JobMatchStatus, ResumeParseStatus


class Resume(Base):
    __tablename__ = "resumes"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[str] = mapped_column(String(16), nullable=False)
    file_path: Mapped[str] = mapped_column(String(512), nullable=False)

    # 简历原文与 AI 结构化解析结果
    raw_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    parsed_data: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    parse_status: Mapped[str] = mapped_column(
        String(16), default=ResumeParseStatus.PENDING, nullable=False
    )
    parse_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # 岗位匹配（由匹配 Agent 异步完成）
    job_match_status: Mapped[str] = mapped_column(
        String(16), default=JobMatchStatus.IDLE, nullable=False
    )
    job_match_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    job_match_analysis: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    interviews: Mapped[list["InterviewSession"]] = relationship(
        back_populates="resume", cascade="all, delete-orphan"
    )
