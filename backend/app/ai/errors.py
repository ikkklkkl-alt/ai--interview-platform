"""可向用户展示的固定配置错误；不包含 Key、连接地址或模型原文。"""

CONFIGURATION_MESSAGES = {
    "llm_key_missing": (
        "未配置模型 API Key，无法进行真实 AI 解析。"
        "请在运行环境中配置 DEEPSEEK_API_KEY、DEEPSEEK_BASE_URL 和 DEEPSEEK_MODEL；"
        "如仅测试流程，可设置 AI_MOCK_MODE=true。Docker 修改项目根目录 .env 后需重建后端和 Worker 容器。"
    ),
    "embedding_key_missing": (
        "未配置向量模型 API Key（DASHSCOPE_API_KEY）。"
        "请配置后重试；如仅测试流程，可设置 AI_MOCK_MODE=true。"
    ),
}


class AIConfigurationError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(CONFIGURATION_MESSAGES[code])


def public_task_error(exc: Exception) -> str:
    if isinstance(exc, AIConfigurationError):
        return CONFIGURATION_MESSAGES[exc.code]
    if type(exc).__name__ == "EvaluationValidationError":
        return "模型评分结果未通过格式、要点或回答证据校验，自动修正仍未成功，请重试评分"
    if type(exc).__name__ == "QuestionValidationError":
        return "生成题目未通过数量、覆盖或简历证据校验，自动修正仍未成功，请重试生成"
    return "处理失败，请重试；如持续失败请联系管理员"


def task_error_code(exc: Exception) -> str:
    if isinstance(exc, AIConfigurationError):
        return exc.code
    name = type(exc).__name__
    if name in ("EvaluationValidationError", "QuestionValidationError"):
        code = getattr(exc, "code", "schema")
        allowed = {"schema", "evidence", "coverage", "follow_up", "required_text", "count",
                   "category", "difficulty", "duplicate", "points", "project"}
        return f"{name}:{code if code in allowed else 'schema'}"
    return name[:64]
