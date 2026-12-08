"""Real PostgreSQL regressions for profile snapshots, evidence and optional follow-ups."""
import asyncio
import importlib.util
from datetime import timedelta
from pathlib import Path
import unittest
from unittest.mock import patch, AsyncMock

from tests.environment import configure_test_environment
configure_test_environment()

from sqlalchemy import select
from app.ai.schemas import AnswerEvaluation
from app.core.database import AsyncSessionLocal
from app.core.security import create_access_token
from app.models import AITask, InterviewAnswer, InterviewFollowUp, InterviewQuestion, InterviewSession, Resume
from app.services.interview_service import build_resume_summary, _aggregate_dimensions
from app.services.task_service import claim_task, find_task, now
from app.tasks.ai_tasks import execute_task
import tests.test_reliability as reliability


def result(answer="original answer", follow_up=True):
    return AnswerEvaluation.model_validate({
        "score": 66.5,
        "rubric": {
            "accuracy": {"score": 80, "reason": "有正确概念", "evidence": [answer]},
            "depth": {"score": 40, "reason": "缺少权衡", "evidence": []},
            "structure": {"score": 82, "reason": "表达清楚", "evidence": [answer]},
        },
        "point_assessments": [{"point": "secret-point", "status": "missing", "reason": "未说明", "evidence": []}],
        "feedback": "请补充方案权衡", "suggested_answer": "先解释原理再说明方案权衡", "priority_improvement": "补充权衡",
        "follow_up": {"question": "这项方案有什么权衡？", "target": "secret-point", "expected_points": ["说明代价"]} if follow_up else None,
    })


class SummaryTests(unittest.TestCase):
    def test_project_details_preserved_without_contact_information(self):
        summary = build_resume_summary({"name": "私密姓名", "email": "private@example.com", "phone": "1234", "skills": ["Redis"],
            "projects": [{"name": "商城", "role": "缓存设计", "description": "缓存商品信息", "tech_stack": ["Redis"], "highlights": ["P99 降低 30%"]}]})
        for fact in ("商城", "缓存设计", "缓存商品信息", "Redis", "P99 降低 30%"):
            self.assertIn(fact, summary)
        for private in ("私密姓名", "private@example.com", "1234"):
            self.assertNotIn(private, summary)

    def test_communication_uses_structure_and_topic_uses_accuracy(self):
        dims, overall = _aggregate_dimensions([{"category": "技术基础", "score": 66.5, "evaluation": result().model_dump()}])
        self.assertEqual(dims["专业知识"], 80)
        self.assertEqual(dims["沟通表达"], 82)
        self.assertIsNone(dims["项目经验"])
        self.assertEqual(overall, 66.5)


@unittest.skipUnless(reliability.TEST_URL, "Set TEST_DATABASE_URL to isolated *_test PostgreSQL")
class QualityDatabaseTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = reliability.DatabaseTests.asyncSetUp
    asyncTearDown = reliability.DatabaseTests.asyncTearDown
    create_session = reliability.DatabaseTests.create_session

    async def score_with_follow_up(self):
        sid, ids = await self.create_session()
        await self.client.post(f"/api/interviews/{sid}/answers", json={"question_id": ids[0], "content": "original answer"})
        with patch("app.ai.answer_evaluator.evaluate_answer", return_value=result()):
            await execute_task("evaluate_answer", *self.deliveries["evaluate_answer"].call_args.kwargs["args"])
        detail = (await self.client.get(f"/api/interviews/{sid}")).json()
        return sid, ids, detail["questions"][0]

    async def test_new_session_profile_snapshot_survives_profile_edit(self):
        payload = {"resume_id": self.resume_id, "direction_code": "backend", "question_count": 4}
        created = await self.client.post("/api/interviews", json=payload)
        sid = created.json()["id"]
        profile = {"skills": ["Redis"], "projects": [{"name": "新项目", "role": "缓存设计", "description": "解决失效问题"}]}
        response = await self.client.patch(f"/api/resumes/{self.resume_id}/profile", json=profile)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["job_match_status"], "idle")
        async with AsyncSessionLocal() as db:
            session = await db.get(InterviewSession, sid)
            self.assertEqual(session.resume_snapshot["skills"], ["Python"])
        with patch("app.rag.retriever.retrieve_similar_questions", new=AsyncMock(return_value=[])):
            await execute_task("generate_questions", *self.deliveries["generate_questions"].call_args.kwargs["args"])
        detail = (await self.client.get(f"/api/interviews/{sid}")).json()
        self.assertEqual(len(detail["questions"]), 4)
        self.assertNotIn("新项目", str(detail["questions"]))

    async def test_profile_edit_blocks_active_matching_and_allows_new_matching_after_edit(self):
        async with AsyncSessionLocal() as db:
            resume = await db.get(Resume, self.resume_id)
            resume.job_match_status = "idle"
            await db.commit()
        await self.client.post(f"/api/jobs/match/{self.resume_id}")
        profile = {"skills": ["Redis"]}
        self.assertEqual((await self.client.patch(f"/api/resumes/{self.resume_id}/profile", json=profile)).status_code, 409)
        await execute_task("match_jobs", *self.deliveries["match_jobs"].call_args.kwargs["args"])
        self.assertEqual((await self.client.patch(f"/api/resumes/{self.resume_id}/profile", json=profile)).status_code, 200)
        await self.client.post(f"/api/jobs/match/{self.resume_id}")
        self.assertEqual(self.deliveries["match_jobs"].call_count, 2)

    async def test_evidence_and_one_follow_up_are_persisted_on_original_answer(self):
        sid, ids, q = await self.score_with_follow_up()
        self.assertEqual(q["answer"]["evaluation"]["rubric"]["accuracy"]["evidence"], ["original answer"])
        self.assertEqual(q["follow_up"]["status"], "ready")
        args = self.deliveries["evaluate_answer"].call_args.kwargs["args"]
        await execute_task("evaluate_answer", *args)
        async with AsyncSessionLocal() as db:
            follow_ups = (await db.execute(select(InterviewFollowUp).where(InterviewFollowUp.question_id == ids[0]))).scalars().all()
            self.assertEqual(len(follow_ups), 1)

    async def test_concurrent_follow_up_answer_is_immutable_and_does_not_change_main_score(self):
        sid, ids, q = await self.score_with_follow_up()
        fid = q["follow_up"]["id"]
        path = f"/api/interviews/{sid}/follow-ups/{fid}/answer"
        replies = await asyncio.gather(*[self.client.post(path, json={"content": "follow-up answer"}) for _ in range(4)])
        self.assertTrue(all(r.status_code == 200 for r in replies), [r.text for r in replies])
        self.deliveries["evaluate_follow_up"].assert_called_once()
        self.assertEqual((await self.client.post(path, json={"content": "changed"})).status_code, 409)
        with patch("app.ai.answer_evaluator.evaluate_answer", return_value=result("follow-up answer", False)) as evaluate:
            await execute_task("evaluate_follow_up", *self.deliveries["evaluate_follow_up"].call_args.kwargs["args"])
            self.assertFalse(evaluate.call_args.kwargs["allow_follow_up"])
        detail = (await self.client.get(f"/api/interviews/{sid}")).json()
        self.assertEqual(detail["questions"][0]["follow_up"]["status"], "completed")
        self.assertEqual(detail["questions"][0]["answer"]["score"], q["answer"]["score"])
        async with AsyncSessionLocal() as db:
            self.assertEqual(len((await db.execute(select(InterviewFollowUp))).scalars().all()), 1)

    async def test_follow_up_failure_retry_uses_same_answer_and_rejects_replacement(self):
        sid, ids, q = await self.score_with_follow_up()
        fid = q["follow_up"]["id"]
        path = f"/api/interviews/{sid}/follow-ups/{fid}/answer"
        await self.client.post(path, json={"content": "follow-up answer"})
        old_args = self.deliveries["evaluate_follow_up"].call_args.kwargs["args"]
        with patch("app.ai.answer_evaluator.evaluate_answer", side_effect=ValueError()):
            with self.assertRaises(RuntimeError):
                await execute_task("evaluate_follow_up", *old_args)
        self.assertEqual((await self.client.post(path, json={"content": "replacement"})).status_code, 409)
        retry = await self.client.post(path, json={"content": "follow-up answer"})
        self.assertEqual(retry.json()["status"], "processing")
        self.assertNotEqual(old_args[1], self.deliveries["evaluate_follow_up"].call_args.kwargs["args"][1])

    async def test_follow_up_processing_prevents_report_but_ready_is_optional(self):
        sid, ids, q = await self.score_with_follow_up()
        async with AsyncSessionLocal() as db:
            for qid in ids[1:]:
                db.add(InterviewAnswer(question_id=qid, content="answer", score=80, status="completed"))
            await db.commit()
        fid = q["follow_up"]["id"]
        await self.client.post(f"/api/interviews/{sid}/follow-ups/{fid}/answer", json={"content": "extra answer"})
        self.assertEqual((await self.client.post(f"/api/interviews/{sid}/complete")).status_code, 400)
        async with AsyncSessionLocal() as db:
            task = await find_task(db, "evaluate_follow_up", fid)
            task.expires_at = now() - timedelta(seconds=1)
            await db.commit()
        # 超时的练习不阻止结束原面试；完成操作会把它标为跳过。
        completed = await self.client.post(f"/api/interviews/{sid}/complete")
        self.assertEqual(completed.status_code, 200, completed.text)
        async with AsyncSessionLocal() as db:
            self.assertEqual((await db.get(InterviewFollowUp, fid)).status, "skipped")
        self.assertEqual((await self.client.post(f"/api/interviews/{sid}/follow-ups/{fid}/answer", json={"content": "extra answer"})).status_code, 400)

    async def test_skipped_follow_up_cannot_be_resubmitted_or_recursively_generated(self):
        sid, ids, q = await self.score_with_follow_up()
        fid = q["follow_up"]["id"]
        response = await self.client.post(f"/api/interviews/{sid}/follow-ups/{fid}/skip")
        self.assertEqual(response.json()["status"], "skipped")
        self.assertEqual((await self.client.post(f"/api/interviews/{sid}/follow-ups/{fid}/answer", json={"content": "x"})).status_code, 409)
        self.deliveries["evaluate_follow_up"].assert_not_called()

    async def test_follow_up_and_profile_reject_other_users_and_wrong_session(self):
        sid, ids, q = await self.score_with_follow_up()
        fid = q["follow_up"]["id"]
        another, _ = await self.create_session()
        self.assertEqual((await self.client.post(f"/api/interviews/{another}/follow-ups/{fid}/answer", json={"content": "x"})).status_code, 404)
        self.client.headers["Authorization"] = "Bearer " + create_access_token(self.other_id)
        for method,path,body in [
            ("PATCH", f"/api/resumes/{self.resume_id}/profile", {"skills": ["x"]}),
            ("POST", f"/api/interviews/{sid}/follow-ups/{fid}/answer", {"content": "x"}),
            ("POST", f"/api/interviews/{sid}/follow-ups/{fid}/skip", None),
        ]:
            self.assertEqual((await self.client.request(method, path, json=body)).status_code, 404)

    async def test_partial_profile_patch_preserves_unsupplied_fields(self):
        original = {"name": "测试姓名", "skills": ["Python"], "projects": [{"name": "商城", "role": "缓存设计"}], "education": [{"school": "示例大学"}]}
        async with AsyncSessionLocal() as db:
            resume = await db.get(Resume, self.resume_id)
            resume.parsed_data = original
            await db.commit()
        unchanged = await self.client.patch(f"/api/resumes/{self.resume_id}/profile", json={})
        self.assertEqual(unchanged.json()["parsed_data"], original)
        changed = await self.client.patch(f"/api/resumes/{self.resume_id}/profile", json={"skills": ["Redis"]})
        profile = changed.json()["parsed_data"]
        self.assertEqual(profile["name"], original["name"])
        self.assertEqual(profile["projects"][0]["role"], "缓存设计")
        self.assertEqual(profile["education"][0]["school"], "示例大学")

    async def test_legacy_whitespace_answer_retries_stored_original(self):
        sid, ids = await self.create_session()
        async with AsyncSessionLocal() as db:
            db.add(InterviewAnswer(question_id=ids[0], content=" original answer ", status="failed"))
            await db.commit()
        response = await self.client.post(f"/api/interviews/{sid}/answers", json={"question_id": ids[0], "content": " original answer "})
        self.assertEqual(response.status_code, 201, response.text)
        with patch("app.ai.answer_evaluator.evaluate_answer", return_value=result()) as evaluate:
            await execute_task("evaluate_answer", *self.deliveries["evaluate_answer"].call_args.kwargs["args"])
            self.assertEqual(evaluate.call_args.args[1], " original answer ")
        detail = (await self.client.get(f"/api/interviews/{sid}")).json()
        self.assertEqual(detail["questions"][0]["answer"]["content"], " original answer ")

    async def test_explicit_rematch_creates_new_task_but_refresh_preserves_result(self):
        path = f"/api/jobs/match/{self.resume_id}"
        self.assertEqual((await self.client.post(path)).json()["status"], "completed")
        self.deliveries["match_jobs"].assert_not_called()
        self.assertEqual((await self.client.post(path + "?force=true")).json()["status"], "processing")
        self.deliveries["match_jobs"].assert_called_once()
        await execute_task("match_jobs", *self.deliveries["match_jobs"].call_args.kwargs["args"])
        self.assertEqual((await self.client.post(path)).json()["status"], "completed")
        self.assertEqual((await self.client.post(path + "?force=true")).json()["status"], "processing")
        self.assertEqual(self.deliveries["match_jobs"].call_count, 2)

    async def test_quality_migration_preserves_legacy_answers(self):
        from alembic.migration import MigrationContext
        from alembic.operations import Operations
        sid, ids = await self.create_session(scored=True)
        spec = importlib.util.spec_from_file_location("quality_migration", Path(__file__).parents[1]/"alembic/versions/0003_interview_quality.py")
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        async with AsyncSessionLocal() as db:
            connection = await db.connection()
            def run(conn):
                with patch.object(migration, "op", Operations(MigrationContext.configure(conn))):
                    migration.downgrade()
                    migration.upgrade()
            await connection.run_sync(run)
            await db.commit()
        detail = (await self.client.get(f"/api/interviews/{sid}")).json()
        self.assertEqual(detail["questions"][0]["answer"]["score"], 80)
        self.assertIsNone(detail["questions"][0]["answer"]["evaluation"])
        self.assertIsNone(detail["questions"][0]["follow_up"])
        async with AsyncSessionLocal() as db:
            session = await db.get(InterviewSession, sid)
            self.assertEqual(session.resume_snapshot["_snapshot_origin"], "upgrade")
            self.assertEqual(session.resume_snapshot["skills"], ["Python"])
