"""业务状态常量与分类/维度映射（避免魔法字符串）。"""
from __future__ import annotations


class ResumeParseStatus:
    PENDING = "pending"
    PARSING = "parsing"
    COMPLETED = "completed"
    FAILED = "failed"


class JobMatchStatus:
    IDLE = "idle"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class InterviewStatus:
    GENERATING = "generating"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"


class AnswerStatus:
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class ReportStatus:
    NONE = "none"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


# 面试题分类（Agent 生成题目时限定在此集合内）
QUESTION_CATEGORIES = [
    "技术基础",
    "项目深挖",
    "算法逻辑",
    "系统设计",
    "行为面试",
    "场景实战",
]

# 报告评分维度
REPORT_DIMENSIONS = [
    "专业知识",
    "项目经验",
    "沟通表达",
    "问题解决",
    "综合素质",
]

# 题目分类 → 报告维度映射（用于聚合评分，一题可影响多个维度）
CATEGORY_DIMENSION_MAP: dict[str, list[str]] = {
    "技术基础": ["专业知识"],
    "系统设计": ["专业知识", "问题解决"],
    "算法逻辑": ["专业知识", "问题解决"],
    "项目深挖": ["项目经验"],
    "行为面试": ["沟通表达", "综合素质"],
    "场景实战": ["问题解决", "综合素质"],
}
