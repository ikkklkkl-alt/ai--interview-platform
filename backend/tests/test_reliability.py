"""Plan A regression tests. Only an explicit *_test PostgreSQL database is accepted.

TEST_DATABASE_URL=postgresql+asyncpg://.../interview_plan_a_test \
    python -m unittest discover -s tests -v

External AI, RAG retrieval and queue delivery are mocked. SQL transactions and row locks are real.
"""
from __future__ import annotations

import asyncio
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from datetime import timedelta
from unittest.mock import AsyncMock, patch

from sqlalchemy.engine import make_url
from tests.environment import configure_test_environment

configure_test_environment()

TEST_URL = os.environ.get("TEST_DATABASE_URL")
if TEST_URL:
    url = make_url(TEST_URL)
    if url.drivername != "postgresql+asyncpg" or not url.database.endswith("_test"):
        raise RuntimeError("TEST_DATABASE_URL must point to an explicitly named *_test PostgreSQL database")
    os.environ["DATABASE_URL"] = TEST_URL
os.environ["AI_MOCK_MODE"] = "true"
os.environ["UPLOAD_DIR"] = tempfile.mkdtemp(prefix="plan-a-uploads-")

import httpx
from pydantic import ValidationError
from sqlalchemy import select, text
from app.core.database import Base, AsyncSessionLocal, WorkerSessionLocal, engine, worker_engine
from app.core.security import create_access_token
from app.main import app
from app.models import AITask, InterviewAnswer, InterviewQuestion, InterviewReport, InterviewSession, JobDirection, Resume, User
from app.schemas.interview import SubmitAnswerIn
from app.services.interview_service import _aggregate_dimensions
from app.services.task_service import claim_task, fail_task, find_task, now, prepare_task, recover_expired, task_result
from app.tasks.ai_tasks import TASKS, execute_task


class PureTests(unittest.TestCase):
    def test_whitespace_answer_rejected_and_input_normalized(self):
        with self.assertRaises(ValidationError):
            SubmitAnswerIn(question_id=1, content=" \n\t")
        self.assertEqual(SubmitAnswerIn(question_id=1, content=" answer ").content, "answer")

    def test_unassessed_is_null_but_real_zero_is_zero(self):
        dims, score = _aggregate_dimensions([{"category": "技术基础", "score": 0}])
        self.assertEqual(dims["专业知识"], 0)
        self.assertIsNone(dims["沟通表达"])
        self.assertEqual(score, 0)
        dims, score = _aggregate_dimensions([{"category": "系统设计", "score": 80}, {"category": "技术基础", "score": 60}])
        self.assertEqual(dims["专业知识"], 70)
        self.assertEqual(dims["问题解决"], 80)
        self.assertEqual(score, 70)


@unittest.skipUnless(TEST_URL, "Set TEST_DATABASE_URL to an isolated *_test PostgreSQL database")
class DatabaseTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertEqual(engine.url.database, make_url(TEST_URL).database, "Refusing to test against a different database")
        # RAG storage unchanged in plan A; tests do not require pgvector installed locally.
        self.tables = [t for t in Base.metadata.sorted_tables if t.name != "question_bank_items"]
        async with engine.begin() as conn:
            await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=self.tables))
            await conn.execute(text("TRUNCATE " + ", ".join(t.name for t in self.tables) + " RESTART IDENTITY CASCADE"))
        self.patchers = [patch.object(task, "apply_async") for task in TASKS.values()]
        self.deliveries = {kind: p.start() for kind, p in zip(TASKS, self.patchers)}
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        async with AsyncSessionLocal() as db:
            user = User(email="test@example.com", name="test", hashed_password="unused")
            other = User(email="other@example.com", name="other", hashed_password="unused")
            db.add_all([user, other])
            await db.flush()
            self.user_id, self.other_id = user.id, other.id
            resume = Resume(user_id=user.id, filename="resume.txt", file_type="txt", file_path="/tmp/unused",
                            parse_status="completed", parsed_data={"skills": ["Python"]}, job_match_status="completed")
            db.add(resume)
            db.add(JobDirection(code="backend", name="后端开发", description="Python", keywords=["Python"], enabled=True, sort_order=1))
            await db.flush()
            self.resume_id = resume.id
            await db.commit()
        self.client.headers["Authorization"] = "Bearer " + create_access_token(self.user_id)

    async def asyncTearDown(self):
        await self.client.aclose()
        for p in self.patchers:
            p.stop()
        await engine.dispose()
        await worker_engine.dispose()

    async def create_session(self, scored=False):
        async with AsyncSessionLocal() as db:
            session = InterviewSession(user_id=self.user_id, resume_id=self.resume_id, direction_code="backend",
                direction_name="后端开发", question_count=4, status="in_progress", report_status="none")
            db.add(session)
            await db.flush()
            ids = []
            for i in range(4):
                q = InterviewQuestion(session_id=session.id, order_index=i+1, category="技术基础", difficulty="中等",
                    content=f"question {i}", reference_answer="secret-reference", expected_points=["secret-point"])
                db.add(q)
                await db.flush()
                ids.append(q.id)
                if scored:
                    db.add(InterviewAnswer(question_id=q.id, content="original answer", score=80, status="completed", feedback="good"))
            await db.commit()
            return session.id, ids

    async def test_concurrent_create_with_same_key_returns_one_session(self):
        payload = {"resume_id": self.resume_id, "direction_code": "backend", "question_count": 4}
        replies = await asyncio.gather(*[self.client.post("/api/interviews", json=payload, headers={"Idempotency-Key": "same-key"}) for _ in range(6)])
        self.assertTrue(all(r.status_code == 201 for r in replies), [r.text for r in replies])
        self.assertEqual(len({r.json()["id"] for r in replies}), 1)
        self.deliveries["generate_questions"].assert_called_once()
        changed = await self.client.post("/api/interviews", json={**payload, "question_count": 6}, headers={"Idempotency-Key": "same-key"})
        self.assertEqual(changed.status_code, 409)

    async def test_concurrent_complete_dispatches_once_and_ready_is_idempotent(self):
        sid, _ = await self.create_session(scored=True)
        replies = await asyncio.gather(*[self.client.post(f"/api/interviews/{sid}/complete") for _ in range(5)])
        self.assertTrue(all(r.status_code == 200 for r in replies))
        self.deliveries["generate_report"].assert_called_once()
        token = self.deliveries["generate_report"].call_args.kwargs["args"][1]
        await execute_task("generate_report", sid, token)
        result = await self.client.get(f"/api/interviews/{sid}/report")
        self.assertEqual(result.json()["status"], "ready", result.text)
        self.assertIsNone(result.json()["report"]["dimension_scores"]["项目经验"])
        again = await self.client.post(f"/api/interviews/{sid}/complete")
        self.assertEqual(again.json()["report_status"], "ready")
        self.deliveries["generate_report"].assert_called_once()

    async def test_empty_legacy_report_can_be_repaired_without_changing_history(self):
        from alembic.migration import MigrationContext
        from alembic.operations import Operations

        empty_id, _ = await self.create_session(scored=True)
        good_id, _ = await self.create_session(scored=True)
        delivery = self.deliveries["generate_report"]
        for sid in (empty_id, good_id):
            await self.client.post(f"/api/interviews/{sid}/complete")
            await execute_task("generate_report", *delivery.call_args.kwargs["args"])
        async with AsyncSessionLocal() as db:
            session = await db.get(InterviewSession, empty_id)
            completed_at = session.completed_at
            session.overall_score = 71
            report = (await db.execute(select(InterviewReport).where(
                InterviewReport.session_id == empty_id))).scalar_one()
            report.overall_score, report.dimension_scores = 71, {"专业知识": 72}
            report.summary, report.strengths, report.improvements, report.action_plan = "", [], [], []
            await db.commit()

        spec = importlib.util.spec_from_file_location("report_migration",
            Path(__file__).parents[1] / "alembic/versions/0004_empty_report_recovery.py")
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        def upgrade(connection):
            with patch.object(migration, "op", Operations(MigrationContext.configure(connection))):
                migration.upgrade()
        async with engine.begin() as conn:
            await conn.run_sync(upgrade)

        self.assertEqual((await self.client.get(f"/api/interviews/{good_id}/report")).json()["status"], "ready")
        self.assertEqual((await self.client.get(f"/api/interviews/{empty_id}/report")).json()["status"], "failed")
        self.assertEqual(delivery.call_count, 2)
        retry = await self.client.post(f"/api/interviews/{empty_id}/complete")
        self.assertEqual(retry.json()["report_status"], "processing")
        await execute_task("generate_report", *delivery.call_args.kwargs["args"])
        self.assertEqual(delivery.call_count, 3)
        result = (await self.client.get(f"/api/interviews/{empty_id}/report")).json()
        self.assertEqual(result["status"], "ready")
        self.assertTrue(result["report"]["summary"])
        self.assertEqual(result["report"]["overall_score"], 71)
        self.assertEqual(result["report"]["dimension_scores"], {"专业知识": 72})
        async with AsyncSessionLocal() as db:
            session = await db.get(InterviewSession, empty_id)
            self.assertEqual((session.status, session.completed_at, session.overall_score),
                             ("completed", completed_at, 71))

    async def test_answers_are_immutable_deduplicated_and_reference_hidden_until_scored(self):
        sid, ids = await self.create_session()
        payload = {"question_id": ids[0], "content": " original answer "}
        replies = await asyncio.gather(*[self.client.post(f"/api/interviews/{sid}/answers", json=payload) for _ in range(4)])
        self.assertTrue(all(r.status_code == 201 for r in replies))
        self.deliveries["evaluate_answer"].assert_called_once()
        data = (await self.client.get(f"/api/interviews/{sid}")).json()
        self.assertEqual(data["questions"][0]["reference_answer"], "")
        self.assertEqual(data["questions"][0]["answer"]["content"], "original answer")
        args = self.deliveries["evaluate_answer"].call_args.kwargs["args"]
        with patch("app.ai.answer_evaluator.evaluate_answer", side_effect=ValueError("private output")):
            with self.assertRaises(RuntimeError):
                await execute_task("evaluate_answer", *args)
        data = (await self.client.get(f"/api/interviews/{sid}")).json()
        self.assertEqual(data["questions"][0]["reference_answer"], "")
        changed = await self.client.post(f"/api/interviews/{sid}/answers", json={**payload, "content": "changed"})
        self.assertEqual(changed.status_code, 409)
        retry = await self.client.post(f"/api/interviews/{sid}/answers", json=payload)
        self.assertEqual(retry.status_code, 201)
        retry_args = self.deliveries["evaluate_answer"].call_args.kwargs["args"]
        self.assertEqual(args[0], retry_args[0])
        await execute_task("evaluate_answer", *retry_args)
        data = (await self.client.get(f"/api/interviews/{sid}")).json()
        self.assertEqual(data["questions"][0]["reference_answer"], "secret-reference")

    async def test_incomplete_and_empty_interviews_cannot_complete(self):
        sid, _ = await self.create_session()
        self.assertEqual((await self.client.post(f"/api/interviews/{sid}/complete")).status_code, 400)
        async with AsyncSessionLocal() as db:
            await db.execute(text("DELETE FROM interview_questions WHERE session_id=:id"), {"id": sid})
            await db.commit()
        self.assertEqual((await self.client.post(f"/api/interviews/{sid}/complete")).status_code, 400)
        self.deliveries["generate_report"].assert_not_called()

    async def test_ownership_on_read_write_and_retries(self):
        sid, ids = await self.create_session()
        self.client.headers["Authorization"] = "Bearer " + create_access_token(self.other_id)
        for method, path, body in [
            ("GET", f"/api/interviews/{sid}", None), ("POST", f"/api/interviews/{sid}/complete", None),
            ("POST", f"/api/interviews/{sid}/retry", None), ("POST", f"/api/resumes/{self.resume_id}/retry", None),
            ("POST", f"/api/jobs/match/{self.resume_id}", None),
            ("POST", f"/api/interviews/{sid}/answers", {"question_id": ids[0], "content": "x"}),
        ]:
            response = await self.client.request(method, path, json=body)
            self.assertEqual(response.status_code, 404, path)
        for delivery in self.deliveries.values():
            delivery.assert_not_called()

    async def test_match_refresh_and_concurrent_start_only_compute_once(self):
        async with AsyncSessionLocal() as db:
            resume = await db.get(Resume, self.resume_id)
            resume.job_match_status = "idle"
            await db.commit()
        path = f"/api/jobs/match/{self.resume_id}"
        self.assertEqual((await self.client.get(path)).json()["status"], "idle")
        self.deliveries["match_jobs"].assert_not_called()
        replies = await asyncio.gather(*[self.client.post(path) for _ in range(5)])
        self.assertTrue(all(r.status_code == 202 for r in replies))
        self.deliveries["match_jobs"].assert_called_once()
        await execute_task("match_jobs", *self.deliveries["match_jobs"].call_args.kwargs["args"])
        self.assertEqual((await self.client.post(path)).json()["status"], "completed")
        self.deliveries["match_jobs"].assert_called_once()

    async def test_queue_failure_report_retry_and_duplicate_worker_message(self):
        sid, _ = await self.create_session(scored=True)
        delivery = self.deliveries["generate_report"]
        delivery.side_effect = ConnectionError("private broker URL")
        response = await self.client.post(f"/api/interviews/{sid}/complete")
        self.assertEqual(response.json()["report_status"], "failed")
        old_args = delivery.call_args.kwargs["args"]
        delivery.side_effect = None
        self.assertEqual((await self.client.post(f"/api/interviews/{sid}/complete")).json()["report_status"], "processing")
        new_args = delivery.call_args.kwargs["args"]
        await execute_task("generate_report", *old_args)
        await asyncio.gather(execute_task("generate_report", *new_args), execute_task("generate_report", *new_args))
        async with AsyncSessionLocal() as db:
            reports = (await db.execute(select(InterviewReport))).scalars().all()
            self.assertEqual(len(reports), 1)
            job = await find_task(db, "generate_report", sid)
            self.assertEqual(job.attempts, 1)

    async def test_expired_worker_cannot_overwrite_retry(self):
        sid, _ = await self.create_session(scored=True)
        await self.client.post(f"/api/interviews/{sid}/complete")
        old_args = self.deliveries["generate_report"].call_args.kwargs["args"]
        running_token = await claim_task("generate_report", *old_args)
        async with AsyncSessionLocal() as db:
            job = await find_task(db, "generate_report", sid)
            job.expires_at = now() - timedelta(seconds=1)
            await db.commit()
        self.assertEqual((await self.client.get(f"/api/interviews/{sid}/report")).json()["status"], "failed")
        await self.client.post(f"/api/interviews/{sid}/complete")
        async with task_result("generate_report", sid, running_token) as db:
            self.assertIsNone(db)
        self.assertIsNone(await fail_task("generate_report", sid, running_token, ValueError(), False))
        await execute_task("generate_report", *self.deliveries["generate_report"].call_args.kwargs["args"])
        self.assertEqual((await self.client.get(f"/api/interviews/{sid}/report")).json()["status"], "ready")

    async def test_transient_failure_retries_are_bounded(self):
        sid, _ = await self.create_session(scored=True)
        await self.client.post(f"/api/interviews/{sid}/complete")
        token = self.deliveries["generate_report"].call_args.kwargs["args"][1]
        with patch("app.ai.report_generator.generate_report_narrative", side_effect=TimeoutError()):
            token = await execute_task("generate_report", sid, token)
            self.assertIsNotNone(token)
            token = await execute_task("generate_report", sid, token)
            self.assertIsNotNone(token)
            with self.assertRaises(RuntimeError):
                await execute_task("generate_report", sid, token)
        async with AsyncSessionLocal() as db:
            job = await find_task(db, "generate_report", sid)
            self.assertEqual((job.status, job.attempts), ("failed", 3))

    async def test_upload_parse_and_generation_retry_mock_flow(self):
        response = await self.client.post("/api/resumes/upload", files={"file": ("resume.txt", b"Python backend developer", "text/plain")})
        self.assertEqual(response.status_code, 201, response.text)
        rid = response.json()["id"]
        with patch("app.ai.resume_parser.parse_resume", side_effect=ValueError("invalid result")):
            with self.assertRaises(RuntimeError):
                await execute_task("parse_resume", *self.deliveries["parse_resume"].call_args.kwargs["args"])
        self.assertEqual((await self.client.post(f"/api/resumes/{rid}/retry")).status_code, 200)
        await execute_task("parse_resume", *self.deliveries["parse_resume"].call_args.kwargs["args"])
        self.assertEqual((await self.client.get(f"/api/resumes/{rid}")).json()["parse_status"], "completed")
        await self.client.post(f"/api/jobs/match/{rid}")
        await execute_task("match_jobs", *self.deliveries["match_jobs"].call_args.kwargs["args"])
        result = await self.client.post("/api/interviews", json={"resume_id": rid, "direction_code": "backend", "question_count": 4})
        self.assertEqual(result.status_code, 201, result.text)
        sid = result.json()["id"]
        with patch("app.rag.retriever.retrieve_similar_questions", new=AsyncMock(return_value=[])):
            with patch("app.ai.question_generator.generate_questions", side_effect=ValueError("invalid questions")):
                with self.assertRaises(RuntimeError):
                    await execute_task("generate_questions", *self.deliveries["generate_questions"].call_args.kwargs["args"])
            await self.client.post(f"/api/interviews/{sid}/retry")
            await execute_task("generate_questions", *self.deliveries["generate_questions"].call_args.kwargs["args"])
        detail = (await self.client.get(f"/api/interviews/{sid}")).json()
        self.assertEqual(len(detail["questions"]), 4)
        self.assertEqual(detail["status"], "in_progress")

    async def test_model_call_does_not_hold_transaction(self):
        sid, _ = await self.create_session(scored=True)
        await self.client.post(f"/api/interviews/{sid}/complete")
        entered, release = asyncio.Event(), asyncio.Event()
        from app.services import interview_service
        original = interview_service.asyncio.to_thread
        async def pause(fn, *args, **kwargs):
            entered.set()
            await release.wait()
            return await original(fn, *args, **kwargs)
        with patch.object(interview_service.asyncio, "to_thread", new=pause):
            work = asyncio.create_task(execute_task("generate_report", *self.deliveries["generate_report"].call_args.kwargs["args"]))
            await asyncio.wait_for(entered.wait(), 5)
            try:
                async with AsyncSessionLocal() as db:
                    count = (await db.execute(text("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND state='idle in transaction'"))).scalar_one()
                    self.assertEqual(count, 0)
            finally:
                release.set()
                await work

    async def test_celery_entrypoint_reuses_worker_across_event_loops(self):
        # .apply executes actual Celery task wrappers; each creates and closes its own loop.
        for _ in range(2):
            sid, _ = await self.create_session(scored=True)
            await self.client.post(f"/api/interviews/{sid}/complete")
            args = self.deliveries["generate_report"].call_args.kwargs["args"]
            result = await asyncio.to_thread(TASKS["generate_report"].apply, args=args, throw=True)
            self.assertTrue(result.successful())
            self.assertEqual((await self.client.get(f"/api/interviews/{sid}/report")).json()["status"], "ready")

    async def test_celery_retry_publishes_rotated_token(self):
        from celery.exceptions import Retry
        from app.tasks.ai_tasks import run_task
        from types import SimpleNamespace
        from unittest.mock import Mock
        sid, _ = await self.create_session(scored=True)
        await self.client.post(f"/api/interviews/{sid}/complete")
        args = self.deliveries["generate_report"].call_args.kwargs["args"]
        fake_task = SimpleNamespace(request=SimpleNamespace(retries=0), retry=Mock(side_effect=Retry()))
        with patch("app.ai.report_generator.generate_report_narrative", side_effect=TimeoutError()):
            with self.assertRaises(Retry):
                await asyncio.to_thread(run_task, fake_task, "generate_report", *args)
        new_args = fake_task.retry.call_args.kwargs["args"]
        self.assertNotEqual(new_args[1], args[1])
        await execute_task("generate_report", *new_args)
        self.assertEqual((await self.client.get(f"/api/interviews/{sid}/report")).json()["status"], "ready")

    async def test_queue_pending_timeout_and_late_delivery(self):
        sid, _ = await self.create_session(scored=True)
        await self.client.post(f"/api/interviews/{sid}/complete")
        args = self.deliveries["generate_report"].call_args.kwargs["args"]
        async with AsyncSessionLocal() as db:
            job = await find_task(db, "generate_report", sid)
            job.expires_at = now() - timedelta(seconds=1)
            await db.commit()
        self.assertIsNone(await claim_task("generate_report", *args))
        response = await self.client.get(f"/api/interviews/{sid}/report")
        self.assertEqual(response.json()["status"], "failed")

    async def test_failed_celery_retry_publication_is_immediately_retryable(self):
        from celery.exceptions import Reject
        from app.tasks.ai_tasks import run_task
        from types import SimpleNamespace
        from unittest.mock import Mock
        sid, _ = await self.create_session(scored=True)
        await self.client.post(f"/api/interviews/{sid}/complete")
        args = self.deliveries["generate_report"].call_args.kwargs["args"]
        fake_task = SimpleNamespace(request=SimpleNamespace(retries=0), retry=Mock(side_effect=Reject("broker unavailable", requeue=False)))
        with patch("app.ai.report_generator.generate_report_narrative", side_effect=TimeoutError()):
            with self.assertRaises(RuntimeError):
                await asyncio.to_thread(run_task, fake_task, "generate_report", *args)
        self.assertEqual((await self.client.get(f"/api/interviews/{sid}/report")).json()["status"], "failed")
        self.assertEqual((await self.client.post(f"/api/interviews/{sid}/complete")).json()["report_status"], "processing")

    async def test_empty_creation_key_is_rejected_before_insert(self):
        payload = {"resume_id": self.resume_id, "direction_code": "backend", "question_count": 4}
        for key in ("", " ", ""):
            response = await self.client.post("/api/interviews", json=payload, headers={"Idempotency-Key": key})
            self.assertEqual(response.status_code, 422)
        self.deliveries["generate_questions"].assert_not_called()

    async def test_concurrent_delete_and_answer_submission_do_not_deadlock(self):
        sid, ids = await self.create_session(scored=True)
        async with AsyncSessionLocal() as submitting:
            # 模拟提交回答已经锁住会话，强制删除请求在同一会话上等待。
            await submitting.execute(select(InterviewSession).where(InterviewSession.id == sid).with_for_update())
            deleting = asyncio.create_task(self.client.delete(f"/api/resumes/{self.resume_id}"))
            try:
                async def wait_for_delete_lock():
                    while True:
                        async with AsyncSessionLocal() as monitor:
                            waiting = (await monitor.execute(text(
                                "SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND wait_event_type='Lock'"
                            ))).scalar_one()
                        if waiting:
                            return
                        await asyncio.sleep(0.01)
                await asyncio.wait_for(wait_for_delete_lock(), 3)
                # 删除必须尚未锁住子答案；旧版先删答案会使这里 NOWAIT 失败。
                answer = (await submitting.execute(select(InterviewAnswer)
                    .where(InterviewAnswer.question_id == ids[0]).with_for_update(nowait=True))).scalar_one()
                self.assertEqual(answer.content, "original answer")
            finally:
                await submitting.rollback()
                response = await asyncio.wait_for(deleting, 5)
            self.assertEqual(response.status_code, 204)

    async def test_new_migration_upgrade_and_downgrade(self):
        from alembic.migration import MigrationContext
        from alembic.operations import Operations
        spec = importlib.util.spec_from_file_location("migration", Path(__file__).parents[1]/"alembic/versions/0002_task_reliability.py")
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        async with engine.begin() as conn:
            def apply(connection):
                with patch.object(migration, "op", Operations(MigrationContext.configure(connection))):
                    migration.downgrade()
                    migration.upgrade()
            await conn.run_sync(apply)
        async with AsyncSessionLocal() as db:
            self.assertEqual((await db.execute(select(AITask))).scalars().all(), [])

    async def test_deleted_entity_ignores_queued_task(self):
        sid, _ = await self.create_session(scored=True)
        await self.client.post(f"/api/interviews/{sid}/complete")
        args = self.deliveries["generate_report"].call_args.kwargs["args"]
        await self.client.delete(f"/api/resumes/{self.resume_id}")
        await execute_task("generate_report", *args)
        async with AsyncSessionLocal() as db:
            job = await find_task(db, "generate_report", sid)
            self.assertEqual(job.error_code, "entity_deleted")


if __name__ == "__main__":
    unittest.main()
