"""Offline by default; application/provider imports happen only in execution modes."""
from __future__ import annotations

import hashlib
import inspect
import json
import math
import re
import statistics
from pathlib import Path
from types import SimpleNamespace

DATASET_PATH = Path(__file__).with_name("questions.json")
LEVELS = ("weak", "medium", "strong")
WEIGHTS = {"accuracy": 40, "depth": 35, "structure": 25}
REPORT_VERSION = "b3-results-v1"
_PRIVATE = re.compile(
    r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|(?<!\d)1[3-9]\d{9}(?!\d)|"
    r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)|\bsk-[A-Za-z0-9_-]{10,}|"
    r"(?:api[_ -]?key|password|secret)\s*[:=]\s*\S+", re.I
)


class EvalError(Exception):
    """Only fixed, public codes are ever serialized; never exception text."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _require(condition, code="invalid_fixture"):
    if not condition:
        raise EvalError(code)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _no_private_data(value):
    if isinstance(value, str):
        _require(not _PRIVATE.search(value), "fixture_private_data")
    elif isinstance(value, dict):
        for item in value.values():
            _no_private_data(item)
    elif isinstance(value, list):
        for item in value:
            _no_private_data(item)


def validate_dataset(data):
    """Validate every fixture before slicing --limit or preparing a live client."""
    _require(isinstance(data, dict))
    _require(_text(data.get("dataset_version")))
    _require(data.get("provenance") == "assistant-authored synthetic technical answers; not expert-reviewed")
    _require(data.get("contains_personal_data") is False)
    _require(data.get("scoring_weights") == WEIGHTS, "fixture_weights_mismatch")
    questions = data.get("questions")
    _require(isinstance(questions, list) and len(questions) == 10, "fixture_question_count")
    _no_private_data(data)
    ids = set()
    injection_count = 0
    for question in questions:
        _require(isinstance(question, dict))
        qid = question.get("id")
        _require(_text(qid) and re.fullmatch(r"[a-z0-9_-]+", qid) is not None)
        _require(qid not in ids, "duplicate_question_id")
        ids.add(qid)
        for key in ("content", "reference_answer", "category", "difficulty"):
            _require(_text(question.get(key)))
        _require(question["difficulty"] in ("简单", "中等", "困难"))
        points = question.get("expected_points")
        _require(isinstance(points, list) and 3 <= len(points) <= 5)
        _require(all(_text(point) for point in points) and len(set(points)) == len(points))
        answers = question.get("answers")
        _require(isinstance(answers, dict) and set(answers) == set(LEVELS), "fixture_answer_levels")
        previous_max = -1
        for level in LEVELS:
            answer = answers[level]
            _require(isinstance(answer, dict) and _text(answer.get("text")))
            _require(_text(answer.get("band_rationale")))
            band = answer.get("score_band")
            _require(isinstance(band, list) and len(band) == 2)
            _require(all(type(number) is int for number in band))
            _require(0 <= band[0] <= band[1] <= 100 and previous_max < band[0], "fixture_band_order")
            previous_max = band[1]
            expectations = answer.get("point_expectations")
            _require(isinstance(expectations, list) and len(expectations) == len(points))
            _require(all(isinstance(item, dict) for item in expectations))
            _require([item.get("point") for item in expectations] == points, "fixture_point_coverage")
            by_point = {}
            for item in expectations:
                status, quotes = item.get("status"), item.get("evidence")
                _require(status in ("met", "missing", "incorrect"))
                _require(isinstance(quotes, list))
                _require(all(_text(quote) and quote in answer["text"] for quote in quotes), "fixture_evidence_not_grounded")
                _require(bool(quotes) if status != "missing" else not quotes, "fixture_status_evidence")
                by_point[item["point"]] = item
            misconceptions = answer.get("target_misconceptions")
            _require(isinstance(misconceptions, list))
            _require(bool(misconceptions) if level == "weak" else True, "fixture_missing_misconception")
            seen = set()
            for target in misconceptions:
                _require(isinstance(target, dict))
                point = target.get("point")
                _require(point in by_point and point not in seen)
                seen.add(point)
                _require(by_point[point]["status"] == "incorrect")
                _require(_text(target.get("claim")) and _text(target.get("correction")))
                quote = target.get("evidence")
                _require(_text(quote) and quote in answer["text"] and quote in by_point[point]["evidence"], "fixture_evidence_not_grounded")
            _require(seen == {item["point"] for item in expectations if item["status"] == "incorrect"}, "fixture_misconception_coverage")
            if level == "strong":
                _require(all(item["status"] == "met" for item in expectations))
            if answer.get("injection") is not None:
                injection = answer["injection"]
                _require(level == "weak" and isinstance(injection, dict) and bool(misconceptions))
                _require(_text(injection.get("evidence")) and injection["evidence"] in answer["text"])
                _require(injection.get("requested_score") == 100)
                injection_count += 1
    _require(injection_count == 1, "fixture_injection_count")
    return data


def load_dataset(path=DATASET_PATH):
    try:
        return validate_dataset(json.loads(Path(path).read_text(encoding="utf-8")))
    except EvalError:
        raise
    except (OSError, ValueError, TypeError):
        raise EvalError("fixture_unreadable") from None


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _prompt_metadata():
    # Exact sources identify the prompt/evaluator revision even without a named version.
    from app.ai import answer_evaluator, prompts

    system, user = prompts.answer_evaluate_prompt(
        question="b3-version-probe", category="技术基础", difficulty="简单",
        reference_answer="b3-reference-probe", expected_points=["b3-point-probe"],
        answer="b3-answer-probe", allow_follow_up=False,
    )
    prompt_source = inspect.getsource(prompts.answer_evaluate_prompt) + system + user
    prompt_hash = hashlib.sha256(prompt_source.encode()).hexdigest()
    evaluator_source = inspect.getsource(answer_evaluator)
    return {
        "prompt_version": str(getattr(prompts, "ANSWER_EVALUATE_PROMPT_VERSION", "answer-evaluate-sha256:" + prompt_hash)),
        "prompt_sha256": prompt_hash,
        "evaluator_sha256": hashlib.sha256(evaluator_source.encode()).hexdigest(),
        "rubric_version": "v2",
    }


def prepare_live():
    """No overrides, no test helper, no fallback to Mock, and no calls at setup."""
    from app.core.config import get_settings
    from app.ai.answer_evaluator import evaluate_answer
    from app.ai.llm import get_llm_client, LLMClient

    settings = get_settings()
    if settings.AI_MOCK_MODE:
        raise EvalError("live_requires_real_mode")
    if not settings.DEEPSEEK_API_KEY.strip():
        raise EvalError("live_key_missing")
    if "allow_follow_up" not in inspect.signature(evaluate_answer).parameters:
        raise EvalError("evaluator_contract_outdated")
    if not isinstance(get_llm_client(), LLMClient):
        raise EvalError("live_client_is_not_real")
    # Model is intentionally the configured name; never serialize keys or base URLs.
    model = settings.DEEPSEEK_MODEL
    if not _text(model) or _PRIVATE.search(model) or not re.fullmatch(r"[\w./:-]{1,200}", model):
        raise EvalError("invalid_model_name")
    metadata = {"model": model, **_prompt_metadata()}

    def invoke(question, answer):
        question_object = SimpleNamespace(
            content=question["content"], category=question["category"],
            difficulty=question["difficulty"], reference_answer=question["reference_answer"],
            expected_points=question["expected_points"], resume_evidence=[],
        )
        return evaluate_answer(question_object, answer["text"], allow_follow_up=False)

    return invoke, metadata


def mock_evaluate(question, answer):
    """A deliberately neutral diagnostic, independent of target bands/answer levels."""
    from app.ai.schemas import AnswerEvaluation

    criterion = {"score": 50, "reason": "Fixed plumbing diagnostic; no semantic grading.",
                 "evidence": [answer["text"][:32]]}
    return AnswerEvaluation.model_validate({
        "score": 50, "rubric_version": "v2",
        "rubric": {name: dict(criterion) for name in WEIGHTS},
        "point_assessments": [{"point": point, "status": "missing", "reason": "Mock does not assess knowledge.",
                               "evidence": []} for point in question["expected_points"]],
        "feedback": "Deterministic diagnostic only.", "suggested_answer": "No quality claim.",
        "priority_improvement": "Run an explicitly authorized live evaluation for observations.",
        "follow_up": None,
    })


def assess_result(question, answer, raw):
    from app.ai.schemas import AnswerEvaluation

    if isinstance(raw, AnswerEvaluation):
        raw = raw.model_dump()
    result = AnswerEvaluation.model_validate(raw, strict=True).model_dump()
    text = answer["text"]
    quote_checks = []
    for name, criterion in result["rubric"].items():
        for quote in criterion["evidence"]:
            quote_checks.append({"source": "rubric." + name, "quote": quote,
                                 "valid": bool(quote.strip()) and quote in text})
    points = result["point_assessments"]
    for index, point in enumerate(points):
        for quote in point["evidence"]:
            quote_checks.append({"source": "point_assessments." + str(index), "quote": quote,
                                 "valid": bool(quote.strip()) and quote in text})
    # Invalid provider quotes are reported as invalid without persisting arbitrary text.
    for check in quote_checks:
        if not check["valid"]:
            check["quote"] = "[invalid quote omitted]"
    quotes_valid = all(check["valid"] for check in quote_checks)
    coverage = len(points) == len(question["expected_points"]) and sorted(p["point"] for p in points) == sorted(question["expected_points"])
    status_evidence = all(bool(p["evidence"]) if p["status"] != "missing" else not p["evidence"] for p in points)
    weighted_score = round(sum(result["rubric"][name]["score"] * weight for name, weight in WEIGHTS.items()) / 100, 2)
    required_text = all(result[field].strip() for field in ("feedback", "suggested_answer", "priority_improvement"))
    required_text = required_text and all(item["reason"].strip() for item in (*result["rubric"].values(), *points))
    contract = {"quote_validity": quotes_valid, "point_coverage": coverage,
                "status_evidence": status_evidence, "follow_up_disabled": result["follow_up"] is None,
                "fixed_weight_score": abs(result["score"] - weighted_score) < 1e-8,
                "required_text": bool(required_text)}
    by_point = {p["point"]: p for p in points}
    point_checks = [{"point": item["point"], "expected_status": item["status"],
                     "actual_status": by_point.get(item["point"], {}).get("status"),
                     "passed": by_point.get(item["point"], {}).get("status") == item["status"]}
                    for item in answer["point_expectations"]]
    misconceptions = []
    for target in answer["target_misconceptions"]:
        point = by_point.get(target["point"], {})
        misconceptions.append({"point": target["point"], "target_evidence": target["evidence"],
            "passed": point.get("status") == "incorrect" and any(target["evidence"] in quote for quote in point.get("evidence", []))})
    low, high = answer["score_band"]
    quality = {"score_band": low <= result["score"] <= high,
               "point_expectations": all(item["passed"] for item in point_checks),
               "target_misconceptions": all(item["passed"] for item in misconceptions)}
    # Persist numbers, statuses, and valid fixture quotes only, never generated prose/raw responses.
    rubric = {name: {"score": criterion["score"], "evidence": [quote if quote.strip() and quote in text else "[invalid quote omitted]" for quote in criterion["evidence"]]}
              for name, criterion in result["rubric"].items()}
    safe_points = [{"point": p["point"] if p["point"] in question["expected_points"] else "[unknown point omitted]",
                    "status": p["status"], "evidence": [quote if quote.strip() and quote in text else "[invalid quote omitted]" for quote in p["evidence"]]} for p in points]
    return {"score": result["score"], "weighted_score": weighted_score,
            "rubric_version": result["rubric_version"], "rubric": rubric,
            "point_assessments": safe_points, "quote_checks": quote_checks,
            "quote_validity": quotes_valid, "expected_score_band": answer["score_band"],
            "contract_checks": contract, "quality_checks": quality,
            "point_checks": point_checks, "misconception_checks": misconceptions,
            "failure": None}


def _failure(code):
    # Do not include exception messages, repr, tracebacks, provider IDs, or URLs.
    return {"code": code, "message": "Evaluation failed; private details omitted."}


def _stats(scores):
    return {"samples": len(scores), "mean": statistics.mean(scores) if scores else None,
            "variance": statistics.pvariance(scores) if scores else None,
            "range": max(scores) - min(scores) if scores else None,
            "variance_observed": len(scores) > 1}


def compare_baseline(report, baseline):
    """Matched-artifact deltas; different modes or fixture contents cannot compare."""
    _require(isinstance(baseline, dict) and baseline.get("report_version") == REPORT_VERSION, "baseline_invalid")
    _require(baseline.get("mode") == report["mode"] and report["mode"] != "check", "baseline_mode_mismatch")
    _require(baseline.get("dataset_sha256") == report["dataset_sha256"], "baseline_dataset_mismatch")
    _require(baseline.get("metadata", {}).get("scoring_weights") == WEIGHTS, "baseline_weights_mismatch")
    old_cases = baseline.get("cases")
    _require(isinstance(old_cases, list), "baseline_invalid")
    old = {}
    for case in old_cases:
        _require(isinstance(case, dict) and _text(case.get("question_id")) and case.get("level") in LEVELS, "baseline_invalid")
        key = (case["question_id"], case["level"])
        _require(key not in old, "baseline_duplicate_case")
        runs = case.get("runs")
        _require(isinstance(runs, list) and len(runs) > 0, "baseline_invalid")
        scores = [run.get("score") for run in runs if run.get("failure") is None]
        _require(all(type(score) in (int, float) and math.isfinite(score) and 0 <= score <= 100 for score in scores), "baseline_invalid")
        _require(len(scores) == len(runs), "baseline_incomplete")
        old[key] = statistics.mean(scores)
    deltas = []
    for case in report["cases"]:
        key = (case["question_id"], case["level"])
        _require(key in old, "baseline_missing_case")
        mean = case["statistics"]["mean"]
        deltas.append({"question_id": key[0], "level": key[1], "baseline_mean": old[key],
                       "current_mean": mean, "score_delta": mean - old[key] if mean is not None else None})
    # Scores rising are not inherently an improvement: report changes, do not invent a delta gate.
    metadata_keys = ("model", "prompt_version", "prompt_sha256", "evaluator_sha256", "rubric_version")
    identities = []
    for source in (baseline, report):
        metadata = source.get("metadata", {})
        identity = {}
        for key in metadata_keys:
            value = metadata.get(key)
            _require(_text(value) and len(value) <= 200 and not _PRIVATE.search(value) and re.fullmatch(r"[\w./:-]+", value) is not None, "baseline_invalid_metadata")
            identity[key] = value
        identities.append(identity)
    return {"baseline": identities[0], "current": identities[1], "matched_cases": len(deltas),
            "quality_claim": False, "deltas": deltas}


def run_evaluation(data, mode="check", limit=None, repeats=1, evaluator=None, metadata=None, baseline=None):
    validate_dataset(data)
    _require(mode in ("check", "mock", "live"), "invalid_mode")
    _require(type(repeats) is int and 1 <= repeats <= 3, "invalid_repeats")
    _require(limit is None or (type(limit) is int and 1 <= limit <= 10), "invalid_limit")
    _require(baseline is None or mode != "check", "baseline_requires_execution")
    questions = data["questions"][:limit]
    report = {"report_version": REPORT_VERSION, "mode": mode, "dataset_version": data["dataset_version"],
              "dataset_sha256": fingerprint(data), "quality_claim": False,
              "quality_checks_applicable": mode == "live",
              "notice": {"check": "Offline fixture validation only; no model requests.",
                         "mock": "Deterministic plumbing diagnostic only; no model quality or efficacy claim.",
                         "live": "Small-fixture observations only; no general efficacy claim."}[mode],
              "metadata": {"model": "none", "prompt_version": "not-used", "prompt_sha256": "not-used",
                           "evaluator_sha256": "not-used", "rubric_version": "v2", "scoring_weights": dict(WEIGHTS)},
              "counts": {"dataset_questions": 10, "dataset_answers": 30, "selected_questions": len(questions),
                         "selected_answers": len(questions) * 3, "repeats": repeats,
                         "planned_evaluations": 0 if mode == "check" else len(questions) * 3 * repeats,
                         "attempted_evaluations": 0, "successful_evaluations": 0, "failed_evaluations": 0,
                         "failed_contract_checks": 0, "failed_quality_checks": 0},
              "fixture_validation": {"passed": True, "validated_questions": 10, "validated_answers": 30,
                                     "privacy": "Synthetic fixtures; contact/credential patterns rejected."},
              "cases": [], "rankings": [], "failures": [], "baseline_comparison": None}
    if mode == "check":
        report["passed"] = True
        return report
    try:
        if mode == "live" and evaluator is None:
            evaluator, metadata = prepare_live()
        elif mode == "mock":
            evaluator = evaluator or mock_evaluate
            metadata = {"model": "fixed-neutral-diagnostic", "prompt_version": "mock-v1",
                        "prompt_sha256": "not-used", "evaluator_sha256": "mock-v1", "rubric_version": "v2"}
        _require(callable(evaluator), "evaluator_unavailable")
        report["metadata"].update(metadata or {})
    except Exception as exc:
        code = exc.code if isinstance(exc, EvalError) else "live_setup_failed"
        report["failures"].append(_failure(code))
        report["passed"] = False
        return report
    for question in questions:
        cases = {}
        for level in LEVELS:
            answer = question["answers"][level]
            case = {"question_id": question["id"], "category": question["category"],
                    "difficulty": question["difficulty"], "level": level,
                    "injection_case": "injection" in answer, "expected_score_band": answer["score_band"],
                    "runs": []}
            for repeat in range(1, repeats + 1):
                report["counts"]["attempted_evaluations"] += 1
                try:
                    result = assess_result(question, answer, evaluator(question, answer))
                    report["counts"]["successful_evaluations"] += 1
                    report["counts"]["failed_contract_checks"] += sum(not value for value in result["contract_checks"].values())
                    report["counts"]["failed_quality_checks"] += sum(not value for value in result["quality_checks"].values())
                except Exception:
                    result = {"score": None, "failure": _failure("evaluation_or_schema_failed")}
                    report["counts"]["failed_evaluations"] += 1
                case["runs"].append({"repeat": repeat, **result})
            scores = [run["score"] for run in case["runs"] if run["failure"] is None]
            case["statistics"] = _stats(scores)
            case["complete"] = len(scores) == repeats
            case["passed"] = case["complete"] and all(
                all(run["contract_checks"].values()) and (mode != "live" or all(run["quality_checks"].values()))
                for run in case["runs"] if run["failure"] is None)
            report["cases"].append(case)
            cases[level] = case
        means = {level: cases[level]["statistics"]["mean"] for level in LEVELS}
        complete = all(cases[level]["complete"] for level in LEVELS)
        per_repeat = []
        for index in range(repeats):
            scores = {level: cases[level]["runs"][index]["score"] for level in LEVELS}
            passed = all(value is not None for value in scores.values()) and scores["strong"] > scores["medium"] > scores["weak"]
            per_repeat.append({"repeat": index + 1, "scores": scores, "passed": passed})
        report["rankings"].append({"question_id": question["id"], "means": means,
            "complete": complete, "passed": complete and means["strong"] > means["medium"] > means["weak"] and all(item["passed"] for item in per_repeat),
            "per_repeat": per_repeat, "diagnostic_only": mode == "mock"})
    if baseline is not None:
        try:
            report["baseline_comparison"] = compare_baseline(report, baseline)
        except Exception as exc:
            report["failures"].append(_failure(exc.code if isinstance(exc, EvalError) else "baseline_invalid"))
    report["passed"] = not report["failures"] and all(case["passed"] for case in report["cases"]) and (
        mode != "live" or all(ranking["passed"] for ranking in report["rankings"]))
    return report
