"""Generate a fixed coverage plan; reject invented facts and duplicate questions."""
from __future__ import annotations

import unicodedata

from app.ai import prompts
from app.ai.llm import get_llm_client
from app.ai.schemas import QuestionSet
from app.core.enums import QUESTION_CATEGORIES


class QuestionValidationError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(f"Question generation validation failed: {code}")


def _normalized(text: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFKC", text).casefold()
                   if not char.isspace() and not unicodedata.category(char).startswith("P"))


def _validate_questions(question_set: QuestionSet, summary: str, plan: list[dict[str, str]]) -> None:
    if len(question_set.questions) != len(plan):
        raise QuestionValidationError("count")
    projects = prompts.resume_projects(summary)
    seen: set[str] = set()
    for question, slot in zip(question_set.questions, plan):
        if question.category not in QUESTION_CATEGORIES or question.category != slot["category"]:
            raise QuestionValidationError("category")
        if question.difficulty not in ("简单", "中等", "困难") or question.difficulty != slot["difficulty"]:
            raise QuestionValidationError("difficulty")
        content = _normalized(question.content)
        if not content or not question.reference_answer.strip():
            raise QuestionValidationError("required_text")
        if content in seen:
            raise QuestionValidationError("duplicate")
        seen.add(content)
        points = [_normalized(point) for point in question.expected_points]
        if not 3 <= len(points) <= 5 or any(not point for point in points) or len(set(points)) != len(points):
            raise QuestionValidationError("points")
        if any(not quote.strip() or quote not in summary for quote in question.resume_evidence):
            raise QuestionValidationError("evidence")
        if question.category == "项目深挖":
            # The cited fact must belong to the project actually named in this question.
            grounded = any(project["name"] in question.content and any(
                (fact in quote or quote in fact) for fact in (project["facts"] or [project["name"]])
                for quote in question.resume_evidence
            ) for project in projects)
            if not grounded:
                raise QuestionValidationError("project")


def generate_questions(
    resume_summary: str,
    direction_name: str,
    bank_context: str,
    question_count: int,
) -> QuestionSet:
    plan = prompts.question_coverage_plan(question_count, bool(prompts.resume_projects(resume_summary)))
    system, user = prompts.question_generate_prompt(resume_summary, direction_name, bank_context, question_count)
    client = get_llm_client()
    for attempt in range(2):
        try:
            raw = client.chat_json("question_generate", system, user, QuestionSet)
            question_set = QuestionSet.model_validate(raw.model_dump() if isinstance(raw, QuestionSet) else raw, strict=True)
            _validate_questions(question_set, resume_summary, plan)
        except ValueError as exc:
            code = exc.code if isinstance(exc, QuestionValidationError) else "schema"
            if attempt:
                raise QuestionValidationError(code) from None
            user = prompts.correction_prompt(user, task="question_generate", failure=code)
            continue
        return question_set
    raise AssertionError("unreachable")
