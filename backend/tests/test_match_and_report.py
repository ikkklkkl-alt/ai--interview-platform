"""岗位目录覆盖与报告内容的回归测试，模拟模型输出。"""
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from app.ai.job_matcher import match_jobs
from app.ai.report_generator import generate_report_narrative
from app.ai.schemas import ReportNarrative


class MatchCoverageTests(unittest.TestCase):
    directions = [{"code": "dev", "name": "开发"}, {"code": "qa", "name": "测试"}]

    def matches(self, *codes):
        return {"matches": [
            {"direction_code": code, "direction_name": "模型返回的错误名称", "score": 80}
            for code in codes
        ]}

    def test_catalog_requires_each_enabled_code_once(self):
        for wrong in [("dev",), ("dev", "dev"), ("dev", "qa", "qa"), ("dev", "unknown")]:
            with self.subTest(wrong=wrong), patch("app.ai.job_matcher.get_llm_client") as client:
                call = client.return_value.chat_json
                call.side_effect = [self.matches(*wrong), self.matches("qa", "dev")]
                output = match_jobs({}, self.directions)
                self.assertEqual(call.call_count, 2)
                self.assertEqual([(m.direction_code, m.direction_name) for m in output.matches],
                                 [("qa", "测试"), ("dev", "开发")])

    def test_invalid_second_response_fails_without_fabricating_matches(self):
        with patch("app.ai.job_matcher.get_llm_client") as client:
            call = client.return_value.chat_json
            call.return_value = self.matches("dev")
            with self.assertRaises(ValueError):
                match_jobs({}, self.directions)
            self.assertEqual(call.call_count, 2)


class ReportContractTests(unittest.TestCase):
    valid = {
        "summary": "能解释技术选型",
        "strengths": ["原理清楚", "案例具体", "表达简洁"],
        "improvements": ["说明成本", "对比方案", "补充数据"],
        "action_plan": ["复盘案例", "记录指标", "比较开销"],
    }

    def test_report_requires_substantive_summary_and_all_sections(self):
        for payload in ({}, {**self.valid, "summary": "  "}, {**self.valid, "strengths": []},
                        {**self.valid, "improvements": ["一", "二", "  "]},
                        {**self.valid, "action_plan": ["一"] * 6}):
            with self.subTest(payload=payload), self.assertRaises(ValidationError):
                ReportNarrative.model_validate(payload)

    def test_report_repairs_once_then_returns_valid_result_or_fails(self):
        with patch("app.ai.report_generator.get_llm_client") as client:
            call = client.return_value.chat_json
            call.side_effect = [{}, self.valid]
            self.assertEqual(generate_report_narrative("开发", "回答").summary, self.valid["summary"])
            self.assertEqual(call.call_count, 2)
            call.reset_mock()
            call.side_effect = [{}, {}]
            with self.assertRaises(ValueError):
                generate_report_narrative("开发", "回答")
            self.assertEqual(call.call_count, 2)
