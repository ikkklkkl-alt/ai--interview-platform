"""AI Agent 的结构化输出 Schema（与各 Agent 提示词中的 JSON 契约一一对应）。"""
from __future__ import annotations
from typing import Annotated, Literal, Optional
from pydantic import BaseModel, Field, StringConstraints


class EducationItem(BaseModel):
    school: str = ""
    degree: str = ""
    major: str = ""
    start_date: str = ""
    end_date: str = ""
    highlights: list[str] = []


class WorkExperienceItem(BaseModel):
    company: str = ""
    title: str = ""
    start_date: str = ""
    end_date: str = ""
    description: str = ""
    achievements: list[str] = []


class ProjectItem(BaseModel):
    name: str = ""
    role: str = ""
    description: str = ""
    tech_stack: list[str] = []
    highlights: list[str] = []


class ParsedResume(BaseModel):
    """简历解析 Agent 输出。"""

    name: str = ""
    email: str = ""
    phone: str = ""
    city: str = ""
    years_of_experience: float = 0
    job_status: str = ""
    education: list[EducationItem] = []
    work_experience: list[WorkExperienceItem] = []
    projects: list[ProjectItem] = []
    skills: list[str] = []
    certificates: list[str] = []
    self_evaluation: str = ""
    strengths: list[str] = []
    weaknesses: list[str] = []
    target_directions: list[str] = []


class JobMatchItem(BaseModel):
    """岗位匹配 Agent 输出的单个岗位评分。"""

    direction_code: str
    direction_name: str = ""
    score: int = Field(ge=0, le=100)
    reasons: list[str] = []


class JobMatchOutput(BaseModel):
    matches: list[JobMatchItem] = []
    overall_analysis: str = ""


class GeneratedQuestion(BaseModel):
    """出题 Agent 输出的单道面试题。"""

    category: str
    difficulty: str  # 简单 / 中等 / 困难
    content: str
    reference_answer: str = ""
    expected_points: list[str] = []
    resume_evidence: list[str] = Field(default_factory=list)


class QuestionSet(BaseModel):
    questions: list[GeneratedQuestion] = []


class CriterionScore(BaseModel):
    score: int = Field(ge=0, le=100, strict=True)
    reason: str = Field(min_length=1)
    evidence: list[str] = Field(default_factory=list)


class RubricScores(BaseModel):
    accuracy: CriterionScore
    depth: CriterionScore
    structure: CriterionScore


class PointAssessment(BaseModel):
    point: str
    status: Literal["met", "missing", "incorrect"]
    reason: str = Field(min_length=1)
    evidence: list[str] = Field(default_factory=list)


class FollowUpSuggestion(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    target: str = Field(min_length=1, max_length=500)
    expected_points: list[str] = Field(min_length=1, max_length=5)


class AnswerEvaluation(BaseModel):
    """模型提供证据与分项分；总分由服务端按固定权重计算。"""
    score: float = Field(default=0, ge=0, le=100)
    rubric_version: Literal["v2"] = "v2"
    rubric: RubricScores
    point_assessments: list[PointAssessment] = Field(default_factory=list)
    feedback: str = Field(min_length=1)
    suggested_answer: str = Field(min_length=1)
    priority_improvement: str = Field(min_length=1)
    follow_up: Optional[FollowUpSuggestion] = None


ReportText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
ReportSection = Annotated[list[ReportText], Field(min_length=3, max_length=5)]


class ReportNarrative(BaseModel):
    """报告 Agent 输出（总分与维度分由服务端根据答题分数聚合计算）。"""

    summary: ReportText
    strengths: ReportSection
    improvements: ReportSection
    action_plan: ReportSection
