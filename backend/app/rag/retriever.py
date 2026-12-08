"""题库 RAG 检索：pgvector 余弦相似度 + LangChain 文本切分（摄入时使用）。"""
from __future__ import annotations
import asyncio
import math
from typing import Any

from sqlalchemy import delete, select

from app.core.database import AsyncSessionLocal, WorkerSessionLocal
from app.models.question_bank import QuestionBankItem


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    return dot / (na * nb) if na and nb else 0.0


def chunk_text(text: str, chunk_size: int = 1500, chunk_overlap: int = 150) -> list[str]:
    """用 LangChain 的 RecursiveCharacterTextSplitter 对长文本分块。

    用于题库摄入时对超长题目/参考答案做分块防护，避免单条记录文本过长影响向量化质量。
    """
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n\n", "\n", "。", "；", "，", " ", ""],
    )
    return splitter.split_text(text)


def _build_ingest_text(item: dict[str, Any]) -> str:
    """构建用于向量化的文本：题目 + 分类 + 参考答案。

    若文本超长，则分块后保留首尾（题目与答案要点通常位于开头，结尾常含总结）。
    """
    parts = [
        item.get("direction_code", ""),
        item.get("category", ""),
        item.get("difficulty", ""),
        item.get("question", ""),
        item.get("reference_answer", ""),
    ]
    text = "\n".join(str(p) for p in parts if p)
    if len(text) > 3000:
        chunks = chunk_text(text)
        text = (chunks[0] if chunks else "") + "\n……\n" + (chunks[-1] if len(chunks) > 1 else "")
    return text



async def retrieve_similar_questions(
    direction_code: str, query_text: str, k: int = 6
) -> list[dict[str, Any]]:
    """从题库中检索与查询文本最相似的 k 道题（同方向）。"""
    from app.ai.embeddings import get_embedding_client

    async with WorkerSessionLocal() as session:
        items = (
            (
                await session.execute(
                    select(QuestionBankItem).where(
                        QuestionBankItem.direction_code == direction_code
                    )
                )
            )
            .scalars()
            .all()
        )
    if not items:
        return []

    embedded = [it for it in items if it.embedding is not None]
    if embedded:
        query_vec = await asyncio.to_thread(
            get_embedding_client().embed_query, query_text
        )
        scored = sorted(
            embedded,
            key=lambda it: _cosine(query_vec, it.embedding),
            reverse=True,
        )[:k]
    else:
        # 题库尚未向量化（无 Embedding Key 且未开 Mock）：退化为同方向取前 k 条
        scored = items[:k]

    return [
        {
            "category": it.category,
            "difficulty": it.difficulty,
            "question": it.question,
            "reference_answer": it.reference_answer,
        }
        for it in scored
    ]


def format_bank_context(items: list[dict[str, Any]]) -> str:
    """将检索结果格式化为出题 Agent 的参考题库上下文。"""
    if not items:
        return ""
    lines = []
    for i, it in enumerate(items, start=1):
        lines.append(
            f"{i}. [{it['category']}·{it['difficulty']}] {it['question']}\n   参考回答：{it['reference_answer'][:200]}"
        )
    return "\n".join(lines)


async def ingest_question_bank(items: list[dict[str, Any]], reset: bool = False) -> int:
    """题库条目向量化并写入数据库（种子脚本与后续运营使用）。"""
    from app.ai.embeddings import get_embedding_client

    async with AsyncSessionLocal() as session:
        if reset:
            await session.execute(delete(QuestionBankItem))

        texts = [_build_ingest_text(item) for item in items]
        try:
            vectors = await asyncio.to_thread(
                get_embedding_client().embed_documents, texts
            )
        except Exception:
            # 无 Embedding Key 且未开 Mock：入库但不带向量，RAG 检索退化为同方向采样
            vectors = [None] * len(items)

        for item, vec in zip(items, vectors):
            session.add(
                QuestionBankItem(
                    direction_code=item["direction_code"],
                    category=item.get("category", "技术基础"),
                    difficulty=item.get("difficulty", "中等"),
                    question=item["question"],
                    reference_answer=item.get("reference_answer", ""),
                    source=item.get("source", "builtin"),
                    embedding=vec,
                )
            )
        await session.commit()
        return len(items)
