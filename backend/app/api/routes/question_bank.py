"""题库统计路由。"""
from __future__ import annotations
from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models import QuestionBankItem

router = APIRouter(prefix="/question-bank", tags=["题库"])


@router.get("/stats")
async def question_bank_stats(db: AsyncSession = Depends(get_db)) -> dict:
    result = await db.execute(
        select(QuestionBankItem.direction_code, func.count(QuestionBankItem.id)).group_by(
            QuestionBankItem.direction_code
        )
    )
    by_direction = {code: count for code, count in result.all()}
    return {"total": sum(by_direction.values()), "by_direction": by_direction}
