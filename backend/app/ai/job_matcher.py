"""岗位匹配 Agent：评估简历与各岗位方向的匹配度。"""
from __future__ import annotations
from typing import Any

from app.ai import prompts
from app.ai.llm import get_llm_client
from app.ai.schemas import JobMatchOutput


def match_jobs(parsed_resume: dict[str, Any], directions: list[dict[str, Any]]) -> JobMatchOutput:
    catalog = {direction["code"]: direction["name"] for direction in directions}
    if not catalog:
        raise ValueError("岗位方向目录为空")

    system, user = prompts.job_match_prompt(parsed_resume, directions)
    client = get_llm_client()
    for attempt in range(2):
        try:
            result = client.chat_json("job_match", system, user, JobMatchOutput)
            output = JobMatchOutput.model_validate(result)
        except ValueError:
            failure = "schema"
        else:
            codes = {match.direction_code for match in output.matches}
            if codes == catalog.keys() and len(output.matches) == len(catalog):
                for match in output.matches:
                    match.direction_name = catalog[match.direction_code]
                return output
            failure = "coverage"
        if attempt == 0:
            user = prompts.correction_prompt(user, task="job_match", failure=failure)
    raise ValueError("岗位匹配结果格式不正确，或未逐一覆盖启用的岗位方向")
