"""简历业务服务：文件文本提取 + 解析任务编排（供 Celery 任务调用）。"""
from __future__ import annotations
import asyncio

from app.core.config import get_settings
from app.core.database import WorkerSessionLocal
from app.services.task_service import task_result
from app.core.enums import ResumeParseStatus
from app.models import Resume


def extract_text_from_file(file_path: str, file_type: str) -> str:
    """从 PDF / DOCX / 纯文本提取简历文本。"""
    if file_type == "pdf":
        from pypdf import PdfReader

        reader = PdfReader(file_path)
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    if file_type == "docx":
        from docx import Document

        doc = Document(file_path)
        parts = [p.text for p in doc.paragraphs]
        for table in doc.tables:
            for row in table.rows:
                parts.append(" | ".join(cell.text.strip() for cell in row.cells))
        return "\n".join(parts)
    # txt / md
    with open(file_path, encoding="utf-8", errors="ignore") as f:
        return f.read()


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    half = limit // 2
    return text[:half] + "\n……（中间内容过长已省略）……\n" + text[-half:]


async def run_resume_parsing(resume_id: int, token: str) -> None:
    """只在读取和写入时开启数据库会话，解析与模型调用在事务外执行。"""
    from app.ai.resume_parser import parse_resume

    async with WorkerSessionLocal() as db:
        resume = await db.get(Resume, resume_id)
        if resume is None:
            return
        file_path, file_type = resume.file_path, resume.file_type

    text = await asyncio.to_thread(extract_text_from_file, file_path, file_type)
    text = _truncate(text.strip(), get_settings().RESUME_TEXT_MAX_CHARS)
    if not text:
        raise ValueError("未能从文件中提取到文本内容")
    parsed = await asyncio.to_thread(parse_resume, text)

    async with task_result("parse_resume", resume_id, token) as db:
        if db is None:
            return
        resume = await db.get(Resume, resume_id)
        resume.raw_text = text
        resume.parsed_data = parsed.model_dump()
        resume.parse_status = ResumeParseStatus.COMPLETED
        resume.parse_error = None
