"""Celery 执行入口：领取令牌、短暂故障重试、持久化失败状态。"""
from __future__ import annotations

import asyncio
import logging
import traceback

from celery.exceptions import Retry
from app.services.task_service import claim_task, fail_task, fail_retry_publication
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)


def is_retryable(exc):
    from openai import APIConnectionError, APITimeoutError, APIStatusError
    import httpx

    if isinstance(exc, (TimeoutError, ConnectionError, APIConnectionError, APITimeoutError, httpx.TransportError)):
        return True
    return isinstance(exc, APIStatusError) and (exc.status_code == 429 or exc.status_code >= 500)


async def execute_task(kind, entity_id, queued_token):
    from app.services.interview_service import run_answer_evaluation, run_question_generation, run_report_generation, run_follow_up_evaluation
    from app.services.job_service import run_job_matching
    from app.services.resume_service import run_resume_parsing

    handlers = {
        "parse_resume": run_resume_parsing,
        "match_jobs": run_job_matching,
        "generate_questions": run_question_generation,
        "evaluate_answer": run_answer_evaluation,
        "generate_report": run_report_generation,
        "evaluate_follow_up": run_follow_up_evaluation,
    }
    token = await claim_task(kind, entity_id, queued_token)
    if token is None:
        return None
    logger.info("task_started kind=%s entity=%s token=%s", kind, entity_id, token)
    try:
        await handlers[kind](entity_id, token)
    except Exception as exc:
        # 保留定位栈帧但不记录模型原文、简历内容、连接串或提供商错误正文。
        logger.error("task_failed kind=%s entity=%s token=%s error_type=%s\n%s",
                     kind, entity_id, token, type(exc).__name__, "".join(traceback.format_tb(exc.__traceback__)))
        next_token = await fail_task(kind, entity_id, token, exc, is_retryable(exc))
        if next_token:
            return next_token
        # Celery 看到失败；对外只传脱敏信息。
        raise RuntimeError(f"AI task failed: {kind}/{entity_id} ({type(exc).__name__})") from None
    logger.info("task_finished kind=%s entity=%s token=%s", kind, entity_id, token)
    return None


def run_task(task, kind, entity_id, token):
    if token is None:
        # 升级前队列中的旧消息没有令牌，不能覆盖升级后的操作。
        logger.warning("legacy_task_ignored kind=%s entity=%s", kind, entity_id)
        return {"status": "ignored"}
    next_token = asyncio.run(execute_task(kind, entity_id, token))
    if next_token:
        try:
            raise task.retry(args=[entity_id, next_token], countdown=min(5 * 2 ** task.request.retries, 30), max_retries=2)
        except Retry:
            raise  # 正常重试通知，Celery 已成功投递下一次执行。
        except Exception as exc:
            logger.error("retry_publish_failed kind=%s entity=%s error_type=%s", kind, entity_id, type(exc).__name__)
            asyncio.run(fail_retry_publication(kind, entity_id, next_token))
            raise RuntimeError(f"AI task retry dispatch failed: {kind}/{entity_id}") from None
    return {"entity_id": entity_id}


@celery_app.task(bind=True, name="ai.parse_resume")
def parse_resume_task(self, resume_id: int, token=None):
    return run_task(self, "parse_resume", resume_id, token)


@celery_app.task(bind=True, name="ai.match_jobs")
def match_jobs_task(self, resume_id: int, token=None):
    return run_task(self, "match_jobs", resume_id, token)


@celery_app.task(bind=True, name="ai.generate_questions")
def generate_questions_task(self, session_id: int, token=None):
    return run_task(self, "generate_questions", session_id, token)


@celery_app.task(bind=True, name="ai.evaluate_answer")
def evaluate_answer_task(self, answer_id: int, token=None):
    return run_task(self, "evaluate_answer", answer_id, token)


@celery_app.task(bind=True, name="ai.generate_report")
def generate_report_task(self, session_id: int, token=None):
    return run_task(self, "generate_report", session_id, token)


@celery_app.task(bind=True, name="ai.evaluate_follow_up")
def evaluate_follow_up_task(self, follow_up_id: int, token=None):
    return run_task(self, "evaluate_follow_up", follow_up_id, token)


TASKS = {
    "parse_resume": parse_resume_task,
    "match_jobs": match_jobs_task,
    "generate_questions": generate_questions_task,
    "evaluate_answer": evaluate_answer_task,
    "generate_report": generate_report_task,
    "evaluate_follow_up": evaluate_follow_up_task,
}
