"""报告生成 Agent：基于完整面试记录生成总结报告与改进建议。"""
from __future__ import annotations
from app.ai import prompts
from app.ai.llm import get_llm_client
from app.ai.schemas import ReportNarrative


def generate_report_narrative(direction_name: str, qa_context: str) -> ReportNarrative:
    system, user = prompts.report_generate_prompt(direction_name, qa_context)
    client = get_llm_client()
    for attempt in range(2):
        try:
            result = client.chat_json("report_generate", system, user, ReportNarrative)
            return ReportNarrative.model_validate(result)
        except ValueError:
            if attempt == 0:
                user = prompts.correction_prompt(user, task="report_generate", failure="schema")
    raise ValueError("模型未能生成完整的面试总结、优势、改进建议与行动计划")
