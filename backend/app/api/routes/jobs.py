"""岗位方向与匹配路由。"""
from __future__ import annotations
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.enums import JobMatchStatus, ResumeParseStatus
from app.core.redis import cache_get_json, cache_set_json
from app.models import JobDirection, JobMatchResult, Resume, User
from app.schemas import DirectionOut, MatchItemOut, MatchResultOut, MatchStartOut

from app.services.task_service import dispatch_task, find_task, prepare_task, recover_expired

router = APIRouter(prefix="/jobs", tags=["岗位"])


@router.get("/directions", response_model=list[DirectionOut])
async def list_directions(db: AsyncSession = Depends(get_db)) -> list[dict]:
    cached = await cache_get_json("job_directions")
    if cached is not None:
        return cached
    result = await db.execute(
        select(JobDirection)
        .where(JobDirection.enabled.is_(True))
        .order_by(JobDirection.sort_order)
    )
    data = [DirectionOut.model_validate(d).model_dump() for d in result.scalars().all()]
    await cache_set_json("job_directions", data, ttl=300)
    return data


async def _get_owned_resume(resume_id: int, user: User, db: AsyncSession) -> Resume:
    resume = await db.get(Resume, resume_id)
    if resume is None or resume.user_id != user.id:
        raise HTTPException(status_code=404, detail="简历不存在")
    return resume


@router.post("/match/{resume_id}", response_model=MatchStartOut, status_code=202)
async def start_match(
    resume_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    force: bool = False,
) -> MatchStartOut:
    await _get_owned_resume(resume_id, user, db)
    await recover_expired(db, "match_jobs", [resume_id])
    resume = (await db.execute(select(Resume).where(Resume.id == resume_id, Resume.user_id == user.id)
        .with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    if resume is None:
        raise HTTPException(status_code=404, detail="简历不存在")
    if resume.parse_status != ResumeParseStatus.COMPLETED:
        raise HTTPException(status_code=400, detail="请等待简历解析完成后再进行岗位匹配")
    if resume.job_match_status == JobMatchStatus.PROCESSING or (resume.job_match_status == JobMatchStatus.COMPLETED and not force):
        return MatchStartOut(resume_id=resume_id, status=resume.job_match_status)
    if resume.job_match_status == JobMatchStatus.COMPLETED and force:
        previous = await find_task(db, "match_jobs", resume_id, lock=True)
        if previous:
            await db.delete(previous)
            await db.flush()
    token = await prepare_task(db, "match_jobs", resume_id)
    await db.commit()
    await dispatch_task(db, "match_jobs", resume_id, token)
    await db.refresh(resume)
    return MatchStartOut(resume_id=resume_id, status=resume.job_match_status)


@router.get("/match/{resume_id}", response_model=MatchResultOut)
async def get_match_result(
    resume_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MatchResultOut:
    resume = await _get_owned_resume(resume_id, user, db)
    await recover_expired(db, "match_jobs", [resume_id])
    result = await db.execute(
        select(JobMatchResult)
        .where(JobMatchResult.resume_id == resume_id)
        .order_by(JobMatchResult.score.desc())
    )
    return MatchResultOut(
        resume_id=resume_id,
        status=resume.job_match_status,
        error=resume.job_match_error,
        overall_analysis=resume.job_match_analysis,
        matches=[MatchItemOut.model_validate(m) for m in result.scalars().all()],
    )
