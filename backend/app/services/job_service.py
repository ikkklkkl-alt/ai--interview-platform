"""岗位匹配业务服务：读快照 → 模型调用 → 原子替换结果。"""
from __future__ import annotations
import asyncio
from sqlalchemy import delete, select
from app.core.database import WorkerSessionLocal
from app.core.enums import JobMatchStatus
from app.models import JobDirection, JobMatchResult, Resume
from app.services.task_service import task_result


async def run_job_matching(resume_id: int, token: str) -> None:
    from app.ai.job_matcher import match_jobs

    async with WorkerSessionLocal() as db:
        resume = await db.get(Resume, resume_id)
        if resume is None:
            return
        if not resume.parsed_data:
            raise ValueError("简历尚未解析完成")
        parsed = resume.parsed_data
        directions = (await db.execute(select(JobDirection)
            .where(JobDirection.enabled.is_(True)).order_by(JobDirection.sort_order))).scalars().all()
        direction_dicts = [
            {"code": d.code, "name": d.name, "description": d.description, "keywords": d.keywords or []}
            for d in directions
        ]
    if not direction_dicts:
        raise ValueError("岗位方向目录为空")
    output = await asyncio.to_thread(match_jobs, parsed, direction_dicts)

    async with task_result("match_jobs", resume_id, token) as db:
        if db is None:
            return
        resume = await db.get(Resume, resume_id)
        await db.execute(delete(JobMatchResult).where(JobMatchResult.resume_id == resume_id))
        for m in output.matches:
            db.add(JobMatchResult(resume_id=resume_id, direction_code=m.direction_code,
                direction_name=m.direction_name, score=float(m.score), reasons=list(m.reasons)))
        resume.job_match_analysis = output.overall_analysis
        resume.job_match_status = JobMatchStatus.COMPLETED
        resume.job_match_error = None
