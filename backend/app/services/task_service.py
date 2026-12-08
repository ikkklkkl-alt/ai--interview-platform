"""任务状态与短事务边界。数据库是真实状态来源，Celery 只负责执行通知。"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import select

from app.core.database import WorkerSessionLocal
from app.ai.errors import public_task_error, task_error_code
from app.models import AITask, InterviewAnswer, InterviewFollowUp, InterviewSession, Resume

logger = logging.getLogger(__name__)
QUEUE_TIMEOUT = timedelta(minutes=15)
RUN_TIMEOUT = timedelta(minutes=11)  # 大于 Celery 的 600 秒硬超时
MAX_ATTEMPTS = 3

# kind -> ORM、业务状态字段、处理中状态、失败状态、可公开的错误字段
TASK_TARGETS = {
    "parse_resume": (Resume, "parse_status", "parsing", "failed", "parse_error"),
    "match_jobs": (Resume, "job_match_status", "processing", "failed", "job_match_error"),
    "generate_questions": (InterviewSession, "status", "generating", "failed", None),
    "evaluate_answer": (InterviewAnswer, "status", "processing", "failed", None),
    "evaluate_follow_up": (InterviewFollowUp, "status", "processing", "failed", "feedback"),
    "generate_report": (InterviewSession, "report_status", "processing", "failed", None),
}


def now():
    return datetime.now(timezone.utc)


async def find_task(db, kind, entity_id, *, lock=False):
    stmt = select(AITask).where(AITask.kind == kind, AITask.entity_id == entity_id)
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt.execution_options(populate_existing=True))).scalar_one_or_none()


async def set_target_state(db, task, *, failed=False, message=None):
    model, field, busy, failure, error_field = TASK_TARGETS[task.kind]
    target = await db.get(model, task.entity_id)
    if target is not None:
        setattr(target, field, failure if failed else busy)
        if error_field:
            setattr(target, error_field, message if failed else None)


async def prepare_task(db, kind, entity_id):
    """调用者须持有业务实体行锁；与业务变更一起提交，再投递消息。"""
    task = await find_task(db, kind, entity_id, lock=True)
    if task is not None and task.status in ("pending", "running", "completed"):
        return None
    if task is None:
        task = AITask(kind=kind, entity_id=entity_id)
        db.add(task)
    task.token = str(uuid4())
    task.status = "pending"
    task.attempts = 0
    task.expires_at = now() + QUEUE_TIMEOUT
    task.error_code = None
    await set_target_state(db, task)
    return task.token


async def dispatch_task(db, kind, entity_id, token):
    """同步队列 IO 移到线程；投递失败仅能终结尚未被 Worker 接收的同一令牌。"""
    if token is None:
        return
    from app.tasks.ai_tasks import TASKS

    try:
        await asyncio.to_thread(TASKS[kind].apply_async, args=[entity_id, token], retry=False)
    except Exception as exc:
        logger.error("queue_dispatch_failed kind=%s entity=%s error_type=%s", kind, entity_id, type(exc).__name__)
        await fail_pending_task(db, kind, entity_id, token)


async def fail_pending_task(db, kind, entity_id, token):
    """投递失败不能覆盖已经开始执行或已经完成的任务。"""
    await lock_target(db, kind, entity_id)
    task = await find_task(db, kind, entity_id, lock=True)
    if task and task.token == token and task.status == "pending":
        task.status = "failed"
        task.error_code = "queue_unavailable"
        await set_target_state(db, task, failed=True, message="任务队列不可用，请稍后重试")
    await db.commit()


async def fail_retry_publication(kind, entity_id, token):
    async with WorkerSessionLocal() as db:
        await fail_pending_task(db, kind, entity_id, token)


async def recover_expired(db, kind, entity_ids):
    """轮询时恢复卡住的业务状态，无需额外部署定时服务。"""
    if not entity_ids:
        return
    # 查询也要锁定实体 -> 任务，所有路径采用相同顺序避免死锁。
    model = TASK_TARGETS[kind][0]
    candidates = (await db.execute(select(AITask.entity_id).where(
        AITask.kind == kind, AITask.entity_id.in_(entity_ids),
        AITask.status.in_(["pending", "running"]), AITask.expires_at < now(),
    ))).scalars().all()
    for entity_id in sorted(candidates):
        await db.execute(select(model).where(model.id == entity_id).with_for_update())
        task = await find_task(db, kind, entity_id, lock=True)
        if task and task.status in ("pending", "running") and task.expires_at < now():
            task.status = "failed"
            task.error_code = "task_timeout"
            await set_target_state(db, task, failed=True, message="任务超时或执行进程中断，请重试")
            logger.warning("task_expired kind=%s entity=%s", kind, entity_id)
    if candidates:
        await db.commit()


async def lock_target(db, kind, entity_id):
    model = TASK_TARGETS[kind][0]
    return (await db.execute(select(model).where(model.id == entity_id)
                            .with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()


async def claim_task(kind, entity_id, token):
    async with WorkerSessionLocal() as db:
        target = await lock_target(db, kind, entity_id)
        task = await find_task(db, kind, entity_id, lock=True)
        if not task or task.token != token or task.status != "pending":
            return None
        if target is None:
            task.status = "failed"
            task.error_code = "entity_deleted"
            await db.commit()
            return None
        if task.expires_at < now():
            task.status = "failed"
            task.error_code = "task_timeout"
            await set_target_state(db, task, failed=True, message="任务等待超时，请重试")
            await db.commit()
            return None
        task.token = str(uuid4())  # 旧投递令牌从此失效；每次执行都拥有独立令牌
        task.status = "running"
        task.attempts += 1
        task.expires_at = now() + RUN_TIMEOUT
        await db.commit()
        return task.token


@asynccontextmanager
async def task_result(kind, entity_id, token):
    """结果与成功状态原子提交；已经超时、被重试或被删除的结果直接丢弃。"""
    async with WorkerSessionLocal() as db:
        target = await lock_target(db, kind, entity_id)
        task = await find_task(db, kind, entity_id, lock=True)
        if target is None or not task or task.token != token or task.status != "running" or task.expires_at < now():
            yield None
            return
        yield db
        task.status = "completed"
        task.error_code = None
        await db.commit()


async def fail_task(kind, entity_id, token, exc, retryable):
    async with WorkerSessionLocal() as db:
        await lock_target(db, kind, entity_id)
        task = await find_task(db, kind, entity_id, lock=True)
        if not task or task.token != token or task.status != "running":
            return None
        task.error_code = task_error_code(exc)
        if retryable and task.attempts < MAX_ATTEMPTS:
            task.token = str(uuid4())
            task.status = "pending"
            task.expires_at = now() + QUEUE_TIMEOUT
            await db.commit()
            return task.token
        task.status = "failed"
        await set_target_state(db, task, failed=True, message=public_task_error(exc))
        await db.commit()
        return None
