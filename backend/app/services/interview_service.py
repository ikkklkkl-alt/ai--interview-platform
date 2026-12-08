"""面试业务服务：题目生成、答题评分、报告生成的编排。"""
from __future__ import annotations
import asyncio
import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, select

from app.core.database import WorkerSessionLocal
from app.core.config import get_settings
from app.services.task_service import task_result
from app.core.enums import (
    AnswerStatus,
    CATEGORY_DIMENSION_MAP,
    InterviewStatus,
    REPORT_DIMENSIONS,
    ReportStatus,
)
from app.models import (
    InterviewAnswer,
    InterviewFollowUp,
    InterviewQuestion,
    InterviewReport,
    InterviewSession,
    Resume,
)


def _fact(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def build_resume_summary(parsed: dict[str, Any]) -> str:
    """保留可核对的经历事实；控制长度，避免无关联系方式进入出题提示。"""
    lines = [
        f"工作年限：{parsed.get('years_of_experience', 0)}年",
        f"求职状态：{_fact(parsed.get('job_status'), 100) or '未提及'}",
        f"技能：{'、'.join(_fact(v, 100) for v in (parsed.get('skills') or [])[:30]) or '未提及'}",
    ]
    for experience in (parsed.get("work_experience") or [])[:4]:
        lines.extend([
            f"经历：{_fact(experience.get('company'), 150)} / {_fact(experience.get('title'), 150)}",
            f"职责：{_fact(experience.get('description'), 800)}",
            f"成果：{'；'.join(_fact(v, 250) for v in (experience.get('achievements') or [])[:6])[:800]}",
        ])
    for project in (parsed.get("projects") or [])[:5]:
        lines.extend([
            f"项目名称：{_fact(project.get('name'), 150)}",
            f"个人职责：{_fact(project.get('role'), 300)}",
            f"项目描述：{_fact(project.get('description'), 1000)}",
            f"项目技术：{'、'.join(_fact(v, 100) for v in (project.get('tech_stack') or [])[:20])}",
            f"项目成果：{'；'.join(_fact(v, 250) for v in (project.get('highlights') or [])[:6])[:1000]}",
        ])
    return "\n".join(lines)


async def run_question_generation(session_id: int, token: str) -> None:
    from app.ai.question_generator import generate_questions
    from app.rag.retriever import format_bank_context, retrieve_similar_questions

    async with WorkerSessionLocal() as db:
        session = await db.get(InterviewSession, session_id)
        if session is None:
            return
        resume = await db.get(Resume, session.resume_id)
        summary = build_resume_summary(session.resume_snapshot if session.resume_snapshot is not None else (resume.parsed_data or {} if resume else {}))
        direction_code, direction_name, count = session.direction_code, session.direction_name, session.question_count

    bank = await retrieve_similar_questions(direction_code, f"{direction_name} {summary}", k=6)
    question_set = await asyncio.to_thread(generate_questions, summary, direction_name, format_bank_context(bank), count)
    async with task_result("generate_questions", session_id, token) as db:
        if db is None:
            return
        session = await db.get(InterviewSession, session_id)
        if session.status != InterviewStatus.GENERATING:
            return
        # 只有尚未进入面试的会话可重建题目；旧结果与新结果在同一事务替换。
        await db.execute(delete(InterviewQuestion).where(InterviewQuestion.session_id == session_id))
        for idx, q in enumerate(question_set.questions, start=1):
            db.add(InterviewQuestion(session_id=session_id, order_index=idx,
                category=q.category, difficulty=q.difficulty, content=q.content,
                reference_answer=q.reference_answer, expected_points=list(q.expected_points),
                resume_evidence=list(q.resume_evidence)))
        session.status = InterviewStatus.IN_PROGRESS


async def run_answer_evaluation(answer_id: int, token: str) -> None:
    from app.ai.answer_evaluator import evaluate_answer

    async with WorkerSessionLocal() as db:
        answer = await db.get(InterviewAnswer, answer_id)
        if answer is None:
            return
        question = await db.get(InterviewQuestion, answer.question_id)
        content = answer.content
        # 仅传已加载的普通字段对象，不在线程中使用 ORM 会话。
        from types import SimpleNamespace
        question_data = SimpleNamespace(content=question.content, category=question.category,
            difficulty=question.difficulty, reference_answer=question.reference_answer,
            expected_points=question.expected_points)
    result = await asyncio.to_thread(evaluate_answer, question_data, content)
    async with task_result("evaluate_answer", answer_id, token) as db:
        if db is None:
            return
        answer = await db.get(InterviewAnswer, answer_id)
        answer.score = float(result.score)
        answer.feedback = result.feedback
        answer.suggested_answer = result.suggested_answer
        answer.evaluation = evaluation_details(result)
        answer.status = AnswerStatus.COMPLETED
        if result.follow_up:
            db.add(InterviewFollowUp(
                question_id=answer.question_id, content=result.follow_up.question,
                target=result.follow_up.target, expected_points=result.follow_up.expected_points,
                status="ready",
            ))


def evaluation_details(result) -> dict[str, Any]:
    from app.ai.prompts import EVALUATION_PROMPT_VERSION
    data = result.model_dump(exclude={"score", "feedback", "suggested_answer", "follow_up"})
    settings = get_settings()
    data.update(model=settings.DEEPSEEK_MODEL, mock=settings.AI_MOCK_MODE, prompt_version=EVALUATION_PROMPT_VERSION)
    return data


async def run_follow_up_evaluation(follow_up_id: int, token: str) -> None:
    from types import SimpleNamespace
    from app.ai.answer_evaluator import evaluate_answer

    async with WorkerSessionLocal() as db:
        follow_up = await db.get(InterviewFollowUp, follow_up_id)
        if follow_up is None:
            return
        original = await db.get(InterviewQuestion, follow_up.question_id)
        data = SimpleNamespace(
            content=follow_up.content, category=original.category, difficulty=original.difficulty,
            reference_answer="", expected_points=follow_up.expected_points,
        )
        content = follow_up.answer_content
    result = await asyncio.to_thread(evaluate_answer, data, content, allow_follow_up=False)
    async with task_result("evaluate_follow_up", follow_up_id, token) as db:
        if db is None:
            return
        follow_up = await db.get(InterviewFollowUp, follow_up_id)
        follow_up.score = float(result.score)
        follow_up.feedback = result.feedback
        follow_up.suggested_answer = result.suggested_answer
        follow_up.evaluation = evaluation_details(result)
        follow_up.status = "completed"


def _aggregate_dimensions(qa_records: list[dict[str, Any]]) -> tuple[dict[str, float | None], float]:
    """按题目分类→维度映射聚合各维度分数与总分。"""
    dimension_totals: dict[str, list[float]] = {d: [] for d in REPORT_DIMENSIONS}
    question_scores: list[float] = []
    for qa in qa_records:
        score = float(qa["score"] or 0)
        question_scores.append(score)
        rubric = (qa.get("evaluation") or {}).get("rubric")
        if not rubric:  # 历史记录保留原有聚合方式，不伪造分项分和证据。
            for dim in CATEGORY_DIMENSION_MAP.get(qa["category"], ["专业知识"]):
                dimension_totals[dim].append(score)
            continue
        dimension_totals["沟通表达"].append(float(rubric["structure"]["score"]))
        for dim in CATEGORY_DIMENSION_MAP.get(qa["category"], ["专业知识"]):
            if dim == "沟通表达":
                continue
            component = "accuracy" if dim == "专业知识" else "depth"
            dimension_totals[dim].append(float(rubric[component]["score"]))
    dimension_scores = {
        dim: round(sum(scores) / len(scores), 1) if scores else None
        for dim, scores in dimension_totals.items()
    }
    overall = round(sum(question_scores) / len(question_scores), 1) if question_scores else 0.0
    return dimension_scores, overall


def _build_qa_context(qa_records: list[dict[str, Any]]) -> str:
    lines = []
    for i, qa in enumerate(qa_records, start=1):
        lines.append(
            f"第{i}题（{qa['category']}·{qa['difficulty']}）：{qa['question']}\n"
            f"  候选人回答：{qa['answer'][:500]}\n"
            f"  评分：{qa['score']}；反馈：{qa['feedback'][:200]}\n"
            f"  优先改进：{(qa.get('evaluation') or {}).get('priority_improvement', '')}\n"
            f"  要点判断：{json.dumps((qa.get('evaluation') or {}).get('point_assessments', []), ensure_ascii=False)}\n"
            f"  追问练习（不计入总分）：{qa.get('follow_up_context', '未练习')}"
        )
    return "\n".join(lines)


async def run_report_generation(session_id: int, token: str) -> None:
    from app.ai.report_generator import generate_report_narrative

    async with WorkerSessionLocal() as db:
        session = await db.get(InterviewSession, session_id)
        if session is None:
            return
        direction_name = session.direction_name
        rows = (await db.execute(select(InterviewQuestion, InterviewAnswer)
            .outerjoin(InterviewAnswer, InterviewAnswer.question_id == InterviewQuestion.id)
            .where(InterviewQuestion.session_id == session_id)
            .order_by(InterviewQuestion.order_index))).all()
        if not rows or any(a is None or a.status != AnswerStatus.COMPLETED for q, a in rows):
            raise ValueError("题目尚未全部评分")
        follow_ups = (await db.execute(select(InterviewFollowUp)
            .join(InterviewQuestion, InterviewQuestion.id == InterviewFollowUp.question_id)
            .where(InterviewQuestion.session_id == session_id))).scalars().all()
        follow_up_context = {f.question_id:
            f"问题：{f.content}；回答：{(f.answer_content or '')[:500]}；练习分：{f.score}；反馈：{f.feedback or ''}"
            for f in follow_ups if f.status == "completed"}
        qa_records = [{"category": q.category, "difficulty": q.difficulty, "question": q.content,
                       "answer": a.content, "score": a.score, "feedback": a.feedback or "",
                       "evaluation": a.evaluation, "follow_up_context": follow_up_context.get(q.id, "未练习")}
                      for q, a in rows]
    dimension_scores, overall = _aggregate_dimensions(qa_records)
    narrative = await asyncio.to_thread(generate_report_narrative, direction_name, _build_qa_context(qa_records))
    async with task_result("generate_report", session_id, token) as db:
        if db is None:
            return
        session = await db.get(InterviewSession, session_id)
        report = (await db.execute(select(InterviewReport).where(InterviewReport.session_id == session_id))).scalar_one_or_none()
        if report is None:
            report = InterviewReport(session_id=session_id)
            db.add(report)
            report.overall_score = overall
            report.dimension_scores = dimension_scores
        report.summary = narrative.summary
        report.strengths = list(narrative.strengths)
        report.improvements = list(narrative.improvements)
        report.action_plan = list(narrative.action_plan)
        session.report_status = ReportStatus.READY
        if session.status != InterviewStatus.COMPLETED:
            session.overall_score = overall
            session.status = InterviewStatus.COMPLETED
            session.completed_at = datetime.now(timezone.utc)
