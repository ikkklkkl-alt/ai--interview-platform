"""简历相关 Schema。"""
from __future__ import annotations
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict


class ResumeOut(BaseModel):
    id: int
    filename: str
    file_type: str
    parse_status: str
    job_match_status: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ResumeDetailOut(ResumeOut):
    parsed_data: Optional[dict[str, Any]] = None
    parse_error: Optional[str] = None
    job_match_error: Optional[str] = None
    job_match_analysis: Optional[str] = None
