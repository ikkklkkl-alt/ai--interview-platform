"""种子数据导入：岗位方向目录 + 面试题库（幂等，可重复执行）。

用法：
    python scripts/seed_question_bank.py            # 增量导入（题库非空时跳过）
    python scripts/seed_question_bank.py --reset    # 清空后重建

说明：
- 题库向量化依赖 Embedding 服务（DashScope 或 Mock 模式）；
  若 Embedding 不可用，条目仍会入库（不带向量），RAG 检索退化为同方向采样。
"""
from __future__ import annotations
import argparse
import asyncio
import json
import logging
import os
import sys

# 确保 backend/ 目录在 sys.path 中（直接运行脚本时 scripts/ 会被加入，而非 backend/）
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import func, select

from app.core.database import AsyncSessionLocal
from app.models import JobDirection, QuestionBankItem
from app.rag.retriever import ingest_question_bank

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("seed")

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
JOB_DIRECTIONS_FILE = os.path.join(DATA_DIR, "job_directions.json")
QUESTION_BANK_FILE = os.path.join(DATA_DIR, "question_bank.json")


async def seed_job_directions() -> int:
    """岗位方向目录：按 code 幂等 upsert。"""
    with open(JOB_DIRECTIONS_FILE, encoding="utf-8") as f:
        directions = json.load(f)

    async with AsyncSessionLocal() as db:
        existing = {
            d.code: d
            for d in (await db.execute(select(JobDirection))).scalars().all()
        }
        added = 0
        for item in directions:
            code = item["code"]
            if code in existing:
                obj = existing[code]
                obj.name = item["name"]
                obj.description = item.get("description", "")
                obj.keywords = item.get("keywords", [])
                obj.enabled = item.get("enabled", True)
                obj.sort_order = item.get("sort_order", 0)
            else:
                db.add(
                    JobDirection(
                        code=code,
                        name=item["name"],
                        description=item.get("description", ""),
                        keywords=item.get("keywords", []),
                        enabled=item.get("enabled", True),
                        sort_order=item.get("sort_order", 0),
                    )
                )
                added += 1
        await db.commit()
    return added


async def seed_question_bank(reset: bool) -> int:
    with open(QUESTION_BANK_FILE, encoding="utf-8") as f:
        items = json.load(f)

    async with AsyncSessionLocal() as db:
        if not reset:
            total = (await db.execute(select(func.count(QuestionBankItem.id)))).scalar_one()
            if total > 0:
                logger.info("题库已有 %s 条记录，跳过导入（--reset 可重建）", total)
                return 0

    return await ingest_question_bank(items, reset=reset)


async def main() -> None:
    parser = argparse.ArgumentParser(description="导入岗位方向与题库种子数据")
    parser.add_argument("--reset", action="store_true", help="清空题库后重建")
    args = parser.parse_args()

    added_directions = await seed_job_directions()
    logger.info("岗位方向目录同步完成，新增 %s 个", added_directions)

    count = await seed_question_bank(args.reset)
    logger.info("题库导入完成：%s 条", count)


if __name__ == "__main__":
    asyncio.run(main())
