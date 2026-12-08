"""面试路由：创建会话 / 列表 / 详情 / 提交回答 / 完成面试 / 报告。"""
from __future__ import annotations
from typing import Optional
from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.enums import (
    AnswerStatus,
    InterviewStatus,
    JobMatchStatus,
    ReportStatus,
    ResumeParseStatus,
)
from app.models import (
    InterviewAnswer,
    InterviewFollowUp,
    InterviewQuestion,
    InterviewReport,
    InterviewSession,
    JobDirection,
    Resume,
    User,
)
from app.schemas import (
    AnswerOut,
    AnswerSubmitOut,
    CompleteOut,
    CreateInterviewIn,
    QuestionOut,
    ReportOut,
    ReportStatusOut,
    SessionDetailOut,
    SessionOut,
    SubmitAnswerIn,
)

from app.services.task_service import dispatch_task, prepare_task, recover_expired
from app.schemas.interview import FollowUpAnswerIn, FollowUpOut

router = APIRouter(prefix="/interviews", tags=["面试"])


async def _get_owned_session(session_id: int, user: User, db: AsyncSession, *, lock=False) -> InterviewSession:
    stmt = select(InterviewSession).where(InterviewSession.id == session_id, InterviewSession.user_id == user.id)
    if lock:
        stmt = stmt.with_for_update()
    session = (await db.execute(stmt.execution_options(populate_existing=True))).scalar_one_or_none()
    if session is None or session.user_id != user.id:
        raise HTTPException(status_code=404, detail="面试记录不存在")
    return session


@router.post("", response_model=SessionOut, status_code=201)
async def create_interview(
    payload: CreateInterviewIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    idempotency_key: Optional[str] = Header(default=None, min_length=1, max_length=128),
) -> InterviewSession:
    user_id = user.id
    if idempotency_key is not None and not idempotency_key.strip():
        raise HTTPException(status_code=422, detail="请求标识不能为空")
    if idempotency_key:
        existing = (await db.execute(select(InterviewSession).where(
            InterviewSession.user_id == user_id, InterviewSession.request_key == idempotency_key))).scalar_one_or_none()
        if existing:
            if (existing.resume_id, existing.direction_code, existing.question_count) != (payload.resume_id, payload.direction_code, payload.question_count):
                raise HTTPException(status_code=409, detail="同一请求标识不能用于不同面试参数")
            return existing
    resume = (await db.execute(select(Resume).where(Resume.id == payload.resume_id)
        .with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    if resume is None or resume.user_id != user_id:
        raise HTTPException(status_code=404, detail="简历不存在")
    if resume.parse_status != ResumeParseStatus.COMPLETED:
        raise HTTPException(status_code=400, detail="请等待简历解析完成后再开始面试")
    if resume.job_match_status != JobMatchStatus.COMPLETED:
        raise HTTPException(status_code=400, detail="请先完成岗位匹配")

    direction_result = await db.execute(
        select(JobDirection).where(JobDirection.code == payload.direction_code, JobDirection.enabled.is_(True))
    )
    direction = direction_result.scalar_one_or_none()
    if direction is None:
        raise HTTPException(status_code=404, detail="岗位方向不存在")

    session = InterviewSession(
        user_id=user_id,
        request_key=idempotency_key,
        resume_id=resume.id,
        direction_code=direction.code,
        direction_name=direction.name,
        question_count=payload.question_count,
        resume_snapshot={**(resume.parsed_data or {}), "_snapshot_origin": "creation"},
        status=InterviewStatus.GENERATING,
        report_status=ReportStatus.NONE,
    )
    db.add(session)
    try:
        await db.flush()
        token = await prepare_task(db, "generate_questions", session.id)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        if not idempotency_key:
            raise
        existing = (await db.execute(select(InterviewSession).where(
            InterviewSession.user_id == user_id, InterviewSession.request_key == idempotency_key))).scalar_one_or_none()
        if existing is None:
            raise
        if (existing.resume_id, existing.direction_code, existing.question_count) != (payload.resume_id, payload.direction_code, payload.question_count):
            raise HTTPException(status_code=409, detail="同一请求标识不能用于不同面试参数")
        return existing
    await dispatch_task(db, "generate_questions", session.id, token)
    await db.refresh(session)
    return session


@router.post("/{session_id}/retry", response_model=SessionOut)
async def retry_questions(session_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await _get_owned_session(session_id, user, db)
    await recover_expired(db, "generate_questions", [session_id])
    session = await _get_owned_session(session_id, user, db, lock=True)
    if session.status != InterviewStatus.FAILED:
        return session
    token = await prepare_task(db, "generate_questions", session_id)
    await db.commit()
    await dispatch_task(db, "generate_questions", session_id, token)
    await db.refresh(session)
    return session


@router.get("", response_model=list[SessionOut])
async def list_interviews(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[InterviewSession]:
    result = await db.execute(
        select(InterviewSession)
        .where(InterviewSession.user_id == user.id)
        .order_by(InterviewSession.started_at.desc())
    )
    sessions = list(result.scalars().all())
    for kind in ("generate_questions", "generate_report"):
        await recover_expired(db, kind, [s.id for s in sessions])
    return sessions


@router.get("/{session_id}", response_model=SessionDetailOut)
async def get_interview(
    session_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SessionDetailOut:
    from sqlalchemy.orm import selectinload

    session = await _get_owned_session(session_id, user, db)
    for kind in ("generate_questions", "generate_report"):
        await recover_expired(db, kind, [session_id])
    questions = (
        (
            await db.execute(
                select(InterviewQuestion)
                .options(selectinload(InterviewQuestion.answer), selectinload(InterviewQuestion.follow_up))
                .where(InterviewQuestion.session_id == session_id)
                .order_by(InterviewQuestion.order_index)
            )
        )
        .scalars()
        .all()
    )
    await recover_expired(db, "evaluate_answer", [q.answer.id for q in questions if q.answer])
    await recover_expired(db, "evaluate_follow_up", [q.follow_up.id for q in questions if q.follow_up])
    # 手动构造：避免 from_attributes 触发会话级懒加载（异步环境下会抛 MissingGreenlet）
    base = SessionOut.model_validate(session)
    detail = SessionDetailOut(**base.model_dump(), questions=[])
    for q in questions:
        q_out = QuestionOut.model_validate(q)
        # 防作弊：未作答前不返回参考答案与评分要点
        if q.answer is None or q.answer.status != AnswerStatus.COMPLETED:
            q_out.reference_answer = ""
            q_out.expected_points = []
        else:
            q_out.answer = AnswerOut.model_validate(q.answer)
        detail.questions.append(q_out)
    return detail


@router.post("/{session_id}/answers", response_model=AnswerSubmitOut, status_code=201)
async def submit_answer(
    session_id: int,
    payload: SubmitAnswerIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AnswerSubmitOut:
    session = await _get_owned_session(session_id, user, db, lock=True)
    if session.status != InterviewStatus.IN_PROGRESS or session.report_status in (ReportStatus.PROCESSING, ReportStatus.READY):
        raise HTTPException(status_code=400, detail="面试未在进行中，无法提交回答")

    question = await db.get(InterviewQuestion, payload.question_id)
    if question is None or question.session_id != session_id:
        raise HTTPException(status_code=404, detail="题目不存在")

    existing = (
        await db.execute(
            select(InterviewAnswer).where(InterviewAnswer.question_id == question.id).with_for_update()
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.content.strip() != payload.content:
            raise HTTPException(status_code=409, detail="已提交的回答不可修改；评分失败时请重试原回答")
        if existing.status != AnswerStatus.FAILED:
            return AnswerSubmitOut(question_id=question.id, status=existing.status)
        answer = existing
    else:
        answer = InterviewAnswer(question_id=question.id, content=payload.content, status=AnswerStatus.PROCESSING)
        db.add(answer)
        await db.flush()
    token = await prepare_task(db, "evaluate_answer", answer.id)
    await db.commit()
    await dispatch_task(db, "evaluate_answer", answer.id, token)
    await db.refresh(answer)
    return AnswerSubmitOut(question_id=question.id, status=answer.status)


async def _owned_follow_up(db, session_id, follow_up_id, *, lock=False):
    statement = select(InterviewFollowUp).join(
        InterviewQuestion, InterviewQuestion.id == InterviewFollowUp.question_id
    ).where(InterviewFollowUp.id == follow_up_id, InterviewQuestion.session_id == session_id)
    if lock:
        statement = statement.with_for_update(of=InterviewFollowUp)
    follow_up = (await db.execute(statement.execution_options(populate_existing=True))).scalar_one_or_none()
    if follow_up is None:
        raise HTTPException(status_code=404, detail="追问不存在")
    return follow_up


@router.post("/{session_id}/follow-ups/{follow_up_id}/answer", response_model=FollowUpOut)
async def answer_follow_up(
    session_id: int, follow_up_id: int, payload: FollowUpAnswerIn,
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
):
    await _get_owned_session(session_id, user, db)
    await _owned_follow_up(db, session_id, follow_up_id)
    await recover_expired(db, "evaluate_follow_up", [follow_up_id])
    session = await _get_owned_session(session_id, user, db, lock=True)
    follow_up = await _owned_follow_up(db, session_id, follow_up_id, lock=True)
    if session.status != InterviewStatus.IN_PROGRESS or session.report_status in (ReportStatus.PROCESSING, ReportStatus.READY):
        raise HTTPException(status_code=400, detail="面试已结束或正在生成报告，无法提交追问")
    if follow_up.status == "skipped":
        raise HTTPException(status_code=409, detail="已跳过该追问")
    if follow_up.answer_content is not None and follow_up.answer_content.strip() != payload.content:
        raise HTTPException(status_code=409, detail="已提交的追问回答不可修改")
    if follow_up.status in ("processing", "completed"):
        return follow_up
    follow_up.answer_content = payload.content
    token = await prepare_task(db, "evaluate_follow_up", follow_up_id)
    await db.commit()
    await dispatch_task(db, "evaluate_follow_up", follow_up_id, token)
    await db.refresh(follow_up)
    return follow_up


@router.post("/{session_id}/follow-ups/{follow_up_id}/skip", response_model=FollowUpOut)
async def skip_follow_up(
    session_id: int, follow_up_id: int, user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    session = await _get_owned_session(session_id, user, db, lock=True)
    follow_up = await _owned_follow_up(db, session_id, follow_up_id, lock=True)
    if session.status != InterviewStatus.IN_PROGRESS or session.report_status in (ReportStatus.PROCESSING, ReportStatus.READY):
        raise HTTPException(status_code=400, detail="面试已结束或正在生成报告")
    if follow_up.status == "processing":
        raise HTTPException(status_code=409, detail="追问正在评分，请等待完成")
    if follow_up.status not in ("completed", "skipped"):
        follow_up.status = "skipped"
        await db.commit()
    return follow_up


@router.post("/{session_id}/complete", response_model=CompleteOut)
async def complete_interview(
    session_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CompleteOut:
    await _get_owned_session(session_id, user, db)
    await recover_expired(db, "generate_report", [session_id])
    follow_up_ids = (await db.execute(select(InterviewFollowUp.id)
        .join(InterviewQuestion, InterviewQuestion.id == InterviewFollowUp.question_id)
        .where(InterviewQuestion.session_id == session_id))).scalars().all()
    await recover_expired(db, "evaluate_follow_up", follow_up_ids)
    session = await _get_owned_session(session_id, user, db, lock=True)
    if session.report_status in (ReportStatus.PROCESSING, ReportStatus.READY):
        return CompleteOut(report_status=session.report_status)
    retry_completed_report = session.status == InterviewStatus.COMPLETED and session.report_status == ReportStatus.FAILED
    if session.status != InterviewStatus.IN_PROGRESS and not retry_completed_report:
        raise HTTPException(status_code=400, detail="面试当前不可完成")
    rows = (await db.execute(select(InterviewQuestion, InterviewAnswer)
        .outerjoin(InterviewAnswer, InterviewAnswer.question_id == InterviewQuestion.id)
        .where(InterviewQuestion.session_id == session_id))).all()
    if not rows or len(rows) != session.question_count or any(a is None or a.status != AnswerStatus.COMPLETED for q, a in rows):
        raise HTTPException(status_code=400, detail="仍有题目未完成评分，请稍后再试")
    follow_ups = (await db.execute(select(InterviewFollowUp)
        .join(InterviewQuestion, InterviewQuestion.id == InterviewFollowUp.question_id)
        .where(InterviewQuestion.session_id == session_id)
        .order_by(InterviewFollowUp.id).with_for_update(of=InterviewFollowUp))).scalars().all()
    if any(f.status == "processing" for f in follow_ups):
        raise HTTPException(status_code=400, detail="追问正在评分，请等待完成后生成报告")
    for follow_up in follow_ups:
        if follow_up.status in ("ready", "failed"):
            follow_up.status = "skipped"
    token = await prepare_task(db, "generate_report", session_id)
    await db.commit()
    await dispatch_task(db, "generate_report", session_id, token)
    await db.refresh(session)
    return CompleteOut(report_status=session.report_status)


@router.get("/{session_id}/report", response_model=ReportStatusOut)
async def get_report(
    session_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ReportStatusOut:
    session = await _get_owned_session(session_id, user, db)
    await recover_expired(db, "generate_report", [session_id])
    if session.report_status == ReportStatus.NONE:
        return ReportStatusOut(status=ReportStatus.NONE)
    if session.report_status == ReportStatus.PROCESSING:
        return ReportStatusOut(status=ReportStatus.PROCESSING)
    if session.report_status == ReportStatus.FAILED:
        return ReportStatusOut(status=ReportStatus.FAILED, error="报告生成失败，请重试")

    report_result = await db.execute(
        select(InterviewReport).where(InterviewReport.session_id == session_id)
    )
    report = report_result.scalar_one_or_none()
    if report is None:
        raise HTTPException(status_code=404, detail="报告不存在")
    return ReportStatusOut(status=ReportStatus.READY, report=ReportOut.model_validate(report))
