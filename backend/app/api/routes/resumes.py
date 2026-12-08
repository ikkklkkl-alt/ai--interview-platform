"""简历路由：上传（异步解析）/ 列表 / 详情 / 删除。"""
from __future__ import annotations
import os
import logging
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.database import get_db
from app.core.enums import ResumeParseStatus
from app.models import InterviewAnswer, InterviewFollowUp, InterviewQuestion, InterviewSession, JobMatchResult, Resume, User
from app.ai.schemas import ParsedResume
from app.schemas import ResumeDetailOut, ResumeOut

from app.services.task_service import dispatch_task, find_task, prepare_task, recover_expired

router = APIRouter(prefix="/resumes", tags=["简历"])

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}


async def _get_owned_resume(resume_id: int, user: User, db: AsyncSession) -> Resume:
    resume = await db.get(Resume, resume_id)
    if resume is None or resume.user_id != user.id:
        raise HTTPException(status_code=404, detail="简历不存在")
    return resume


@router.post("/upload", response_model=ResumeOut, status_code=201)
async def upload_resume(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Resume:
    settings = get_settings()
    filename = file.filename or "resume"
    ext = os.path.splitext(filename)[1].lower()
    if ext == ".doc":
        raise HTTPException(status_code=400, detail="暂不支持旧版 .doc 格式，请另存为 .docx")

    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="仅支持 PDF / DOCX / TXT / Markdown 格式")

    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    stored_name = f"{uuid4().hex}{ext}"
    dest = os.path.join(settings.UPLOAD_DIR, stored_name)

    size = 0
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    try:
        with open(dest, "wb") as out:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"文件超过 {settings.MAX_UPLOAD_SIZE_MB}MB 限制",
                    )
                out.write(chunk)
        if size == 0:
            raise HTTPException(status_code=400, detail="不能上传空文件")
    except Exception:
        if os.path.exists(dest):
            os.remove(dest)
        raise

    resume = Resume(
        user_id=user.id,
        filename=filename,
        file_type=ext.lstrip("."),
        file_path=dest,
    )
    db.add(resume)
    try:
        await db.flush()
        token = await prepare_task(db, "parse_resume", resume.id)
        await db.commit()
    except Exception:
        await db.rollback()
        if os.path.exists(dest):
            os.remove(dest)
        raise
    await dispatch_task(db, "parse_resume", resume.id, token)
    await db.refresh(resume)
    return resume


@router.post("/{resume_id}/retry", response_model=ResumeOut)
async def retry_resume(resume_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await _get_owned_resume(resume_id, user, db)
    await recover_expired(db, "parse_resume", [resume_id])
    resume = (await db.execute(select(Resume).where(Resume.id == resume_id, Resume.user_id == user.id)
        .with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    if resume is None:
        raise HTTPException(status_code=404, detail="简历不存在")
    if resume.parse_status != ResumeParseStatus.FAILED:
        return resume
    token = await prepare_task(db, "parse_resume", resume_id)
    await db.commit()
    await dispatch_task(db, "parse_resume", resume_id, token)
    await db.refresh(resume)
    return resume


@router.get("", response_model=list[ResumeOut])
async def list_resumes(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[Resume]:
    result = await db.execute(
        select(Resume).where(Resume.user_id == user.id).order_by(Resume.created_at.desc())
    )
    resumes = list(result.scalars().all())
    for kind in ("parse_resume", "match_jobs"):
        await recover_expired(db, kind, [r.id for r in resumes])
    return resumes


@router.patch("/{resume_id}/profile", response_model=ResumeDetailOut)
async def update_profile(
    resume_id: int, payload: ParsedResume, user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _get_owned_resume(resume_id, user, db)
    await recover_expired(db, "match_jobs", [resume_id])
    resume = (await db.execute(select(Resume).where(Resume.id == resume_id, Resume.user_id == user.id)
        .with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    if resume is None:
        raise HTTPException(status_code=404, detail="简历不存在")
    if resume.parse_status != "completed":
        raise HTTPException(status_code=400, detail="请等待解析完成后再确认画像")
    if resume.job_match_status == "processing":
        raise HTTPException(status_code=409, detail="岗位匹配进行中，请完成后再修改画像")
    supplied = payload.model_dump(exclude_unset=True)
    if not supplied:
        return resume
    profile = ParsedResume.model_validate({**(resume.parsed_data or {}), **supplied}).model_dump()
    if resume.parsed_data == profile:
        return resume
    resume.parsed_data = profile
    resume.job_match_status = "idle"
    resume.job_match_error = None
    resume.job_match_analysis = None
    await db.execute(delete(JobMatchResult).where(JobMatchResult.resume_id == resume_id))
    previous_task = await find_task(db, "match_jobs", resume_id, lock=True)
    if previous_task:
        await db.delete(previous_task)
    await db.commit()
    return resume


@router.get("/{resume_id}", response_model=ResumeDetailOut)
async def get_resume(
    resume_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Resume:
    resume = await _get_owned_resume(resume_id, user, db)
    for kind in ("parse_resume", "match_jobs"):
        await recover_expired(db, kind, [resume_id])
    return resume


@router.delete("/{resume_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_resume(
    resume_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # 与任务和提交回答保持父记录 -> 子记录的锁顺序，避免 ORM 级联删除反向加锁。
    resume = (await db.execute(select(Resume).where(Resume.id == resume_id, Resume.user_id == user.id)
        .with_for_update())).scalar_one_or_none()
    if resume is None:
        raise HTTPException(status_code=404, detail="简历不存在")
    await db.execute(select(InterviewSession.id).where(InterviewSession.resume_id == resume_id)
        .order_by(InterviewSession.id).with_for_update())
    await db.execute(select(InterviewAnswer.id)
        .join(InterviewQuestion, InterviewQuestion.id == InterviewAnswer.question_id)
        .join(InterviewSession, InterviewSession.id == InterviewQuestion.session_id)
        .where(InterviewSession.resume_id == resume_id)
        .order_by(InterviewAnswer.id).with_for_update(of=InterviewAnswer))
    await db.execute(select(InterviewFollowUp.id)
        .join(InterviewQuestion, InterviewQuestion.id == InterviewFollowUp.question_id)
        .join(InterviewSession, InterviewSession.id == InterviewQuestion.session_id)
        .where(InterviewSession.resume_id == resume_id)
        .order_by(InterviewFollowUp.id).with_for_update(of=InterviewFollowUp))
    file_path = resume.file_path
    await db.delete(resume)
    await db.commit()
    try:
        if os.path.exists(file_path):
            os.remove(file_path)
    except OSError:
        logging.getLogger(__name__).warning("resume_file_cleanup_failed resume_id=%s", resume_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
