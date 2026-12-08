"""配置失败必须可解释；无真实 API 调用、数据库或队列依赖。"""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from tests.environment import configure_test_environment

configure_test_environment()

from app.ai.errors import AIConfigurationError, public_task_error
from app.ai.llm import LLMClient, _build_client
from app.ai.mock_client import MockLLMClient
from app.ai.embeddings import DashScopeEmbeddingClient
from app.ai.schemas import ParsedResume
from app.services.resume_service import extract_text_from_file
from app.tasks.ai_tasks import is_retryable


class ConfigurationTests(unittest.TestCase):
    def test_real_mode_without_key_fails_explicitly_instead_of_using_mock(self):
        settings = SimpleNamespace(AI_MOCK_MODE=False, DEEPSEEK_API_KEY="")
        with patch("app.ai.llm.get_settings", return_value=settings):
            with self.assertRaises(AIConfigurationError) as result:
                _build_client.__wrapped__()
        self.assertEqual(result.exception.code, "llm_key_missing")
        self.assertIn("DEEPSEEK_API_KEY", public_task_error(result.exception))
        self.assertFalse(is_retryable(result.exception))

    def test_whitespace_key_is_missing(self):
        with patch("app.ai.llm.get_settings", return_value=SimpleNamespace(DEEPSEEK_API_KEY=" \t")):
            with self.assertRaises(AIConfigurationError):
                LLMClient()

    def test_mock_requires_explicit_selection(self):
        with patch("app.ai.llm.get_settings", return_value=SimpleNamespace(AI_MOCK_MODE=True)):
            self.assertIsInstance(_build_client.__wrapped__(), MockLLMClient)

    def test_embedding_key_error_is_identifiable(self):
        settings = SimpleNamespace(DASHSCOPE_API_KEY="", EMBEDDING_MODEL="test", EMBEDDING_DIMENSION=3)
        with patch("app.ai.embeddings.get_settings", return_value=settings):
            with self.assertRaises(AIConfigurationError) as result:
                DashScopeEmbeddingClient()
        self.assertEqual(result.exception.code, "embedding_key_missing")

    def test_unknown_exception_does_not_leak_provider_details(self):
        message = public_task_error(RuntimeError("secret-key and private resume"))
        self.assertNotIn("secret-key", message)
        self.assertNotIn("private resume", message)

    def test_utf8_txt_and_markdown_extract_and_parse_in_explicit_mock(self):
        content = "# 测试简历\n姓名：测试用户\n技能：Python、Vue\n项目：模拟面试平台\n"
        with tempfile.TemporaryDirectory() as directory:
            for extension in ("txt", "md"):
                path = Path(directory) / f"resume.{extension}"
                path.write_text(content, encoding="utf-8")
                extracted = extract_text_from_file(str(path), extension)
                self.assertEqual(extracted, content)
                from app.ai.resume_parser import parse_resume
                with patch("app.ai.resume_parser.get_llm_client", return_value=MockLLMClient()):
                    self.assertIsInstance(parse_resume(extracted), ParsedResume)
