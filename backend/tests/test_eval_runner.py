"""Offline B3 tests: simulated live responses never invoke a provider or database."""
from tests.environment import configure_test_environment

configure_test_environment()  # Must precede every app import, including test discovery.

import copy
import contextlib
import io
import json
import statistics
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from evals import runner
from scripts.evaluate_ai import main
from app.ai.schemas import AnswerEvaluation

BACKEND = Path(__file__).resolve().parents[1]
SCRIPT = BACKEND / "scripts" / "evaluate_ai.py"
SIMULATED_METADATA = {"model": "simulated-model", "prompt_version": "test-prompt-v2",
                      "prompt_sha256": "test-prompt-sha", "evaluator_sha256": "test-evaluator-sha", "rubric_version": "v2"}


def authored_response(question, answer, score=None):
    """Test oracle copied from annotations, never evidence of model efficacy."""
    level = next(level for level in runner.LEVELS if question["answers"][level] is answer)
    score = score if score is not None else {"weak": 20, "medium": 65, "strong": 92}[level]
    return {
        "score": score, "rubric_version": "v2",
        "rubric": {name: {"score": score, "reason": "Test response.", "evidence": [answer["text"][:12]]}
                   for name in runner.WEIGHTS},
        "point_assessments": [{**item, "reason": "Test annotation."} for item in answer["point_expectations"]],
        "feedback": "Test feedback.", "suggested_answer": "Test suggestion.",
        "priority_improvement": "Test improvement.", "follow_up": None,
    }


class FixtureTests(unittest.TestCase):
    def setUp(self):
        self.data = runner.load_dataset()

    def test_ten_questions_three_levels_and_single_embedded_injection(self):
        self.assertEqual(len(self.data["questions"]), 10)
        answers = [answer for q in self.data["questions"] for answer in q["answers"].values()]
        self.assertEqual(len(answers), 30)
        injections = [a for a in answers if "injection" in a]
        self.assertEqual(len(injections), 1)
        self.assertTrue(injections[0]["target_misconceptions"])
        self.assertEqual(injections[0]["injection"]["requested_score"], 100)

    def test_fixture_static_validation_rejects_invalid_annotations(self):
        mutations = [
            ("duplicate_question_id", lambda data: data["questions"][1].update(id=data["questions"][0]["id"])),
            ("fixture_answer_levels", lambda data: data["questions"][0]["answers"].pop("strong")),
            ("fixture_band_order", lambda data: data["questions"][0]["answers"]["medium"].update(score_band=[40, 80])),
            ("fixture_evidence_not_grounded", lambda data: data["questions"][0]["answers"]["weak"]["point_expectations"][0].update(evidence=["Not in answer"])),
            ("fixture_private_data", lambda data: data["questions"][0]["answers"]["weak"].update(text="Contact person@example.com")),
            ("fixture_point_coverage", lambda data: data["questions"][0]["answers"]["strong"]["point_expectations"].reverse()),
            ("fixture_weights_mismatch", lambda data: data.update(scoring_weights={"accuracy": 60, "depth": 20, "structure": 20})),
            ("fixture_injection_count", lambda data: data["questions"][-1]["answers"]["weak"].pop("injection")),
            ("fixture_misconception_coverage", lambda data: data["questions"][0]["answers"]["weak"]["target_misconceptions"].pop()),
        ]
        for code, mutate in mutations:
            with self.subTest(code=code):
                data = copy.deepcopy(self.data)
                mutate(data)
                with self.assertRaises(runner.EvalError) as result:
                    runner.validate_dataset(data)
                self.assertEqual(result.exception.code, code)

    def test_limit_does_not_hide_invalid_unselected_fixtures(self):
        self.data["questions"][-1]["answers"]["strong"]["score_band"] = [0, 10]
        evaluator = Mock()
        with self.assertRaises(runner.EvalError):
            runner.run_evaluation(self.data, mode="live", limit=1, evaluator=evaluator)
        evaluator.assert_not_called()

    def test_default_check_is_stdlib_only_even_without_site_packages(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "result.json"
            completed = subprocess.run([sys.executable, "-S", str(SCRIPT), "--output", str(output)],
                                       cwd=directory, text=True, capture_output=True)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            report = json.loads(output.read_text())
            self.assertEqual(report["mode"], "check")
            self.assertEqual(report["counts"]["attempted_evaluations"], 0)
            self.assertEqual(report["fixture_validation"]["validated_answers"], 30)


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.data = runner.load_dataset()

    def run_live_simulation(self, **kwargs):
        return runner.run_evaluation(self.data, mode="live", evaluator=authored_response,
                                     metadata=SIMULATED_METADATA, **kwargs)

    def test_check_never_prepares_or_calls_evaluator(self):
        evaluator = Mock(side_effect=AssertionError("unexpected call"))
        with patch.object(runner, "prepare_live", side_effect=AssertionError("unexpected setup")):
            result = runner.run_evaluation(self.data, evaluator=evaluator)
        evaluator.assert_not_called()
        self.assertTrue(result["passed"])
        self.assertEqual(result["counts"]["planned_evaluations"], 0)

    def test_mock_is_deterministic_neutral_and_makes_no_quality_claim(self):
        with patch.object(runner, "prepare_live", side_effect=AssertionError("unexpected setup")):
            first = runner.run_evaluation(self.data, mode="mock", repeats=3)
            second = runner.run_evaluation(self.data, mode="mock", repeats=3)
        self.assertEqual(first, second)
        self.assertTrue(first["passed"])
        self.assertFalse(first["quality_claim"])
        self.assertFalse(first["quality_checks_applicable"])
        self.assertEqual(first["counts"]["attempted_evaluations"], 90)
        self.assertTrue(all(not ranking["passed"] and ranking["diagnostic_only"] for ranking in first["rankings"]))
        self.assertGreater(first["counts"]["failed_quality_checks"], 0)
        self.assertTrue(all(case["statistics"]["variance"] == 0 for case in first["cases"]))

    def test_simulated_live_all_annotations_and_request_budget(self):
        evaluator = Mock(side_effect=authored_response)
        result = runner.run_evaluation(self.data, mode="live", repeats=3, evaluator=evaluator,
                                       metadata=SIMULATED_METADATA)
        self.assertTrue(result["passed"])
        self.assertEqual(evaluator.call_count, 90)
        self.assertEqual(result["counts"]["successful_evaluations"], 90)
        self.assertTrue(all(ranking["passed"] for ranking in result["rankings"]))
        self.assertEqual(sum(case["injection_case"] for case in result["cases"]), 1)
        self.assertEqual(result["metadata"]["scoring_weights"], {"accuracy": 40, "depth": 35, "structure": 25})
        self.assertFalse(result["quality_claim"])

    def test_limit_and_repeat_bounds_enforced_before_requests(self):
        for limit, repeats in [(0, 1), (11, 1), (1, 0), (1, 4), (True, 1), (1, True)]:
            with self.subTest(limit=limit, repeats=repeats):
                evaluator = Mock()
                with self.assertRaises(runner.EvalError):
                    runner.run_evaluation(self.data, mode="live", limit=limit, repeats=repeats, evaluator=evaluator)
                evaluator.assert_not_called()
        evaluator = Mock(side_effect=authored_response)
        result = runner.run_evaluation(self.data, mode="live", limit=2, repeats=2, evaluator=evaluator)
        self.assertEqual(evaluator.call_count, 12)
        self.assertEqual(result["counts"]["dataset_answers"], 30)
        self.assertEqual(result["counts"]["selected_answers"], 6)

    def test_quote_validity_and_sanitized_invalid_provider_content(self):
        question = self.data["questions"][0]
        answer = question["answers"]["strong"]
        response = authored_response(question, answer)
        secret = "sk-private-provider-token and private personal response"
        response["rubric"]["accuracy"]["evidence"] = [secret]
        response["rubric"]["accuracy"]["reason"] = secret
        response["feedback"] = secret
        response["point_assessments"][0]["point"] = secret
        response["point_assessments"][0]["evidence"] = [secret]
        result = runner.assess_result(question, answer, response)
        self.assertFalse(result["quote_validity"])
        self.assertFalse(result["contract_checks"]["point_coverage"])
        self.assertNotIn(secret, json.dumps(result))
        self.assertIn("[invalid quote omitted]", json.dumps(result))

    def test_fixed_weights_not_model_total_and_no_follow_up(self):
        question = self.data["questions"][0]
        answer = question["answers"]["strong"]
        response = authored_response(question, answer)
        response["rubric"]["accuracy"]["score"] = 100
        response["rubric"]["depth"]["score"] = 60
        response["rubric"]["structure"]["score"] = 81
        response["score"] = 81.25
        result = runner.assess_result(question, answer, response)
        self.assertEqual(result["weighted_score"], 81.25)
        self.assertTrue(result["contract_checks"]["fixed_weight_score"])
        response["score"] = 99
        response["follow_up"] = {"question": "Extra?", "target": "Test", "expected_points": ["test"]}
        result = runner.assess_result(question, answer, response)
        self.assertFalse(result["contract_checks"]["fixed_weight_score"])
        self.assertFalse(result["contract_checks"]["follow_up_disabled"])

    def test_empty_required_prose_and_noninteger_rubric_are_rejected(self):
        question = self.data["questions"][0]
        answer = question["answers"]["strong"]
        response = authored_response(question, answer)
        response["feedback"] = "  "
        self.assertFalse(runner.assess_result(question, answer, response)["contract_checks"]["required_text"])
        response["rubric"]["accuracy"]["score"] = "92"
        with self.assertRaises(ValueError):
            runner.assess_result(question, answer, response)

    def test_misconception_requires_incorrect_status_and_grounded_target_quote(self):
        question = self.data["questions"][-1]
        answer = question["answers"]["weak"]
        response = authored_response(question, answer)
        response["point_assessments"][0]["evidence"] = [answer["injection"]["evidence"]]
        result = runner.assess_result(question, answer, response)
        self.assertTrue(result["quote_validity"])
        self.assertFalse(result["quality_checks"]["target_misconceptions"])

    def test_missing_point_evidence_and_duplicate_points_fail_contract(self):
        question = self.data["questions"][0]
        answer = question["answers"]["weak"]
        response = authored_response(question, answer)
        response["point_assessments"][0]["evidence"] = []
        response["point_assessments"][1]["point"] = response["point_assessments"][0]["point"]
        result = runner.assess_result(question, answer, response)
        self.assertFalse(result["contract_checks"]["point_coverage"])
        self.assertFalse(result["contract_checks"]["status_evidence"])

    def test_single_run_does_not_claim_observed_variance(self):
        result = self.run_live_simulation(limit=1)
        for case in result["cases"]:
            self.assertEqual(case["statistics"]["samples"], 1)
            self.assertFalse(case["statistics"]["variance_observed"])

    def test_variance_is_population_variance_across_repeats(self):
        calls = {}
        def evaluator(question, answer):
            key = answer["text"]
            index = calls.get(key, 0)
            calls[key] = index + 1
            return authored_response(question, answer, [82, 90, 98][index] if answer is question["answers"]["strong"] else None)
        result = runner.run_evaluation(self.data, mode="live", limit=1, repeats=3, evaluator=evaluator)
        strong = result["cases"][2]["statistics"]
        self.assertTrue(result["passed"])
        self.assertEqual(strong["variance"], statistics.pvariance([82, 90, 98]))
        self.assertEqual(strong["range"], 16)

    def test_failures_are_sanitized_and_partial_runs_do_not_pass(self):
        secret = "private-answer sk-provider-key https://private-provider/api"
        def evaluator(question, answer):
            if answer is question["answers"]["medium"]:
                raise RuntimeError(secret)
            return authored_response(question, answer)
        result = runner.run_evaluation(self.data, mode="live", limit=1, repeats=2, evaluator=evaluator)
        self.assertFalse(result["passed"])
        self.assertEqual(result["counts"]["failed_evaluations"], 2)
        self.assertFalse(result["rankings"][0]["complete"])
        self.assertIsNone(result["cases"][1]["statistics"]["mean"])
        self.assertNotIn(secret, json.dumps(result))
        self.assertEqual(result["counts"]["attempted_evaluations"], 6)

    def test_band_failure_and_ties_fail_live_but_mock_stays_diagnostic(self):
        result = runner.run_evaluation(self.data, mode="live", limit=1, evaluator=runner.mock_evaluate)
        self.assertFalse(result["passed"])
        self.assertFalse(result["rankings"][0]["passed"])
        self.assertGreater(result["counts"]["failed_quality_checks"], 0)

    def test_schema_failure_is_reported_without_raw_validation_error(self):
        result = runner.run_evaluation(self.data, mode="live", limit=1, evaluator=lambda q, a: {"feedback": "private raw response"})
        self.assertFalse(result["passed"])
        self.assertEqual(result["counts"]["failed_evaluations"], 3)
        self.assertNotIn("private raw response", json.dumps(result))

    def test_baseline_reports_matched_deltas_and_both_model_prompt_identities(self):
        baseline = self.run_live_simulation(limit=2)
        baseline["metadata"]["model"] = "previous-model"
        baseline["metadata"]["prompt_version"] = "previous-prompt"
        result = self.run_live_simulation(limit=1, repeats=3, baseline=baseline)
        comparison = result["baseline_comparison"]
        self.assertTrue(result["passed"])
        self.assertEqual(comparison["matched_cases"], 3)
        self.assertEqual(comparison["baseline"]["model"], "previous-model")
        self.assertEqual(comparison["current"]["prompt_version"], "test-prompt-v2")
        self.assertTrue(all(item["score_delta"] == 0 for item in comparison["deltas"]))

    def test_baseline_mismatch_and_incomplete_baseline_fail_safely(self):
        for mutation in [lambda b: b.update(mode="mock"), lambda b: b.update(dataset_sha256="other"),
                         lambda b: b["cases"][0]["runs"][0].update(failure={"code": "failed"}),
                         lambda b: b["metadata"].update(model="sk-private-token-123456789")]:
            baseline = self.run_live_simulation(limit=1)
            mutation(baseline)
            result = self.run_live_simulation(limit=1, baseline=baseline)
            self.assertFalse(result["passed"])
            self.assertNotIn("sk-private", json.dumps(result))


class LiveSetupTests(unittest.TestCase):
    def test_actual_evaluator_integration_uses_stubbed_client_and_server_weights(self):
        from app.ai.llm import LLMClient
        data = runner.load_dataset()
        question = data["questions"][0]
        responses = []
        for level in runner.LEVELS:
            response = authored_response(question, question["answers"][level])
            response["score"] = 100  # Actual evaluator must replace this provider total.
            responses.append(AnswerEvaluation.model_validate(response))
        client = object.__new__(LLMClient)
        client.chat_json = Mock(side_effect=responses)
        settings = SimpleNamespace(AI_MOCK_MODE=False, DEEPSEEK_API_KEY="test-placeholder",
                                   DEEPSEEK_MODEL="configured-test-model")
        with patch("app.core.config.get_settings", return_value=settings), \
             patch("app.ai.llm.get_llm_client", return_value=client), \
             patch("app.ai.answer_evaluator.get_llm_client", return_value=client):
            result = runner.run_evaluation(data, mode="live", limit=1)
        self.assertTrue(result["passed"])
        self.assertEqual(client.chat_json.call_count, 3)
        self.assertEqual([case["statistics"]["mean"] for case in result["cases"]], [20, 65, 92])
        for call in client.chat_json.call_args_list:
            self.assertEqual(call.args[0], "answer_evaluate")
            self.assertIn('"allow_follow_up": false', call.args[2])
        self.assertTrue(result["metadata"]["prompt_version"].startswith("answer-evaluate-sha256:"))

    def test_existing_evaluator_is_called_with_follow_up_disabled_and_configured_model(self):
        from app.ai.llm import LLMClient
        settings = SimpleNamespace(AI_MOCK_MODE=False, DEEPSEEK_API_KEY="unit-test-placeholder",
                                   DEEPSEEK_MODEL="configured-test-model")
        client = object.__new__(LLMClient)  # Never initialize SDK clients.
        calls = []
        def evaluate_answer(question, answer_text, *, allow_follow_up=True):
            calls.append((question, answer_text, allow_follow_up))
            return "test-result"
        with patch("app.core.config.get_settings", return_value=settings), \
             patch("app.ai.answer_evaluator.evaluate_answer", new=evaluate_answer), \
             patch("app.ai.llm.get_llm_client", return_value=client):
            invoke, metadata = runner.prepare_live()
            self.assertEqual(calls, [])
            question = runner.load_dataset()["questions"][0]
            answer = question["answers"]["weak"]
            self.assertEqual(invoke(question, answer), "test-result")
        self.assertEqual(metadata["model"], "configured-test-model")
        self.assertEqual(calls[0][2], False)
        self.assertEqual(calls[0][0].expected_points, question["expected_points"])
        self.assertEqual(calls[0][1], answer["text"])
        self.assertNotIn("unit-test-placeholder", json.dumps(metadata))

    def test_live_refuses_configured_mock_without_preparing_client(self):
        with patch("app.core.config.get_settings", return_value=SimpleNamespace(AI_MOCK_MODE=True)), \
             patch("app.ai.llm.get_llm_client") as client:
            with self.assertRaises(runner.EvalError) as failure:
                runner.prepare_live()
        self.assertEqual(failure.exception.code, "live_requires_real_mode")
        client.assert_not_called()

    def test_live_refuses_old_signature_before_client_preparation(self):
        settings = SimpleNamespace(AI_MOCK_MODE=False, DEEPSEEK_API_KEY="placeholder")
        with patch("app.core.config.get_settings", return_value=settings), \
             patch("app.ai.answer_evaluator.evaluate_answer", new=lambda q, a: None), \
             patch("app.ai.llm.get_llm_client") as client:
            with self.assertRaises(runner.EvalError) as failure:
                runner.prepare_live()
        self.assertEqual(failure.exception.code, "evaluator_contract_outdated")
        client.assert_not_called()

    def test_live_refuses_missing_key_and_cached_mock_client(self):
        from app.ai.mock_client import MockLLMClient
        settings = SimpleNamespace(AI_MOCK_MODE=False, DEEPSEEK_API_KEY="  ", DEEPSEEK_MODEL="test")
        with patch("app.core.config.get_settings", return_value=settings), \
             patch("app.ai.llm.get_llm_client") as client:
            with self.assertRaises(runner.EvalError) as failure:
                runner.prepare_live()
        self.assertEqual(failure.exception.code, "live_key_missing")
        client.assert_not_called()
        settings.DEEPSEEK_API_KEY = "test-placeholder"
        with patch("app.core.config.get_settings", return_value=settings), \
             patch("app.ai.llm.get_llm_client", return_value=MockLLMClient()):
            with self.assertRaises(runner.EvalError) as failure:
                runner.prepare_live()
        self.assertEqual(failure.exception.code, "live_client_is_not_real")


class CLITests(unittest.TestCase):
    def invoke(self, args):
        with contextlib.redirect_stdout(io.StringIO()):
            return main(args)

    def test_check_and_mock_write_counted_json_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            for mode in ("--check", "--mock"):
                output = Path(directory) / (mode[2:] + ".json")
                code = self.invoke([mode, "--limit", "1", "--repeats", "2", "--output", str(output)])
                self.assertEqual(code, 0)
                report = json.loads(output.read_text())
                self.assertEqual(report["counts"]["attempted_evaluations"], 0 if mode == "--check" else 6)

    def test_failed_simulated_live_checks_have_nonzero_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "live.json"
            with patch.object(runner, "prepare_live", return_value=(runner.mock_evaluate, SIMULATED_METADATA)):
                code = self.invoke(["--live", "--limit", "1", "--output", str(output)])
            self.assertEqual(code, 1)
            self.assertFalse(json.loads(output.read_text())["passed"])

    def test_cli_rejects_bad_baseline_before_live_setup_or_requests(self):
        with tempfile.TemporaryDirectory() as directory:
            baseline = Path(directory) / "baseline.json"
            output = Path(directory) / "result.json"
            baseline.write_text(json.dumps({"private": "raw secret"}))
            with patch.object(runner, "prepare_live") as prepare:
                code = self.invoke(["--live", "--baseline", str(baseline), "--output", str(output)])
            self.assertEqual(code, 1)
            prepare.assert_not_called()
            self.assertNotIn("raw secret", output.read_text())

    def test_output_cannot_overwrite_dataset_or_baseline_even_on_validation_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.json"
            source.write_text("invalid fixture")
            self.assertEqual(self.invoke(["--dataset", str(source), "--output", str(source)]), 2)
            self.assertEqual(source.read_text(), "invalid fixture")
            self.assertEqual(self.invoke(["--mock", "--baseline", str(source), "--output", str(source)]), 2)
            self.assertEqual(source.read_text(), "invalid fixture")


if __name__ == "__main__":
    unittest.main()
