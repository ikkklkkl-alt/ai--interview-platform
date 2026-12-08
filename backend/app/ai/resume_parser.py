"""简历解析 Agent：从简历原文提取结构化信息。"""
from __future__ import annotations
from app.ai import prompts
from app.ai.llm import get_llm_client
from app.ai.schemas import ParsedResume


def parse_resume(resume_text: str) -> ParsedResume:
    system, user = prompts.resume_parse_prompt(resume_text)
    return get_llm_client().chat_json("resume_parse", system, user, ParsedResume)  # type: ignore[return-value]
