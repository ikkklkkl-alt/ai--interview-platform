"""Evidence-grounded answer grading with one bounded validation repair."""
from __future__ import annotations

from typing import TYPE_CHECKING

from app.ai import prompts
from app.ai.llm import get_llm_client
from app.ai.schemas import AnswerEvaluation

if TYPE_CHECKING:
    from app.models import InterviewQuestion


class EvaluationValidationError(ValueError):
    """Fixed local codes: provider text must never become repair instructions."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(f"Answer evaluation validation failed: {code}")


def _validate_evaluation(
    result: AnswerEvaluation, expected_points: list[str], answer: str, allow_follow_up: bool,
) -> None:
    assessments = result.point_assessments
    points = [assessment.point for assessment in assessments]
    if len(points) != len(expected_points) or len(set(points)) != len(points) or set(points) != set(expected_points):
        raise EvaluationValidationError("coverage")

    criteria = (result.rubric.accuracy, result.rubric.depth, result.rubric.structure)
    for item in (*criteria, *assessments):
        if not item.reason.strip():
            raise EvaluationValidationError("required_text")
        if any(not quote.strip() or quote not in answer for quote in item.evidence):
            raise EvaluationValidationError("evidence")
    for assessment in assessments:
        if assessment.status in ("met", "incorrect") and not assessment.evidence:
            raise EvaluationValidationError("evidence")
        if assessment.status == "missing" and assessment.evidence:
            raise EvaluationValidationError("evidence")
    if any(not text.strip() for text in (result.feedback, result.suggested_answer, result.priority_improvement)):
        raise EvaluationValidationError("required_text")

    follow_up = result.follow_up
    if follow_up is not None:
        unmet = {item.point for item in assessments if item.status != "met"}
        if not allow_follow_up or follow_up.target not in unmet:
            raise EvaluationValidationError("follow_up")
        if (not follow_up.question.strip() or any(not point.strip() for point in follow_up.expected_points)
                or len({point.strip() for point in follow_up.expected_points}) != len(follow_up.expected_points)):
            raise EvaluationValidationError("follow_up")


def evaluate_answer(
    question: InterviewQuestion, answer_text: str, *, allow_follow_up: bool = True,
) -> AnswerEvaluation:
    expected_points = list(question.expected_points or [])
    if (any(not isinstance(point, str) or not point.strip() for point in expected_points)
            or len(set(expected_points)) != len(expected_points)):
        raise EvaluationValidationError("coverage")
    system, user = prompts.answer_evaluate_prompt(
        question=question.content,
        category=question.category,
        difficulty=question.difficulty,
        reference_answer=question.reference_answer,
        expected_points=expected_points,
        answer=answer_text,
        allow_follow_up=allow_follow_up,
    )
    client = get_llm_client()
    for attempt in range(2):
        try:
            raw = client.chat_json("answer_evaluate", system, user, AnswerEvaluation)
            result = AnswerEvaluation.model_validate(raw.model_dump() if isinstance(raw, AnswerEvaluation) else raw, strict=True)
            _validate_evaluation(result, expected_points, answer_text, allow_follow_up)
        except ValueError as exc:
            code = exc.code if isinstance(exc, EvaluationValidationError) else "schema"
            if attempt:
                raise EvaluationValidationError(code) from None
            user = prompts.correction_prompt(user, task="answer_evaluate", failure=code)
            continue
        result.score = round((40 * result.rubric.accuracy.score + 35 * result.rubric.depth.score
                              + 25 * result.rubric.structure.score) / 100, 2)
        return result
    raise AssertionError("unreachable")
