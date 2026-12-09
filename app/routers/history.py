"""Маршруты просмотра и управления историей запросов."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import SearchHistory
from app.schemas import HistoryItemOut, ParsedSearchParams

router = APIRouter(prefix="/api/history", tags=["history"])


@router.get("", response_model=list[HistoryItemOut])
def list_history(db: Session = Depends(get_db)) -> list[HistoryItemOut]:
    """Возвращает последние сохранённые поисковые запросы."""
    rows = db.scalars(
        select(SearchHistory)
        .order_by(SearchHistory.created_at.desc(), SearchHistory.id.desc())
        .limit(50)
    ).all()

    return [
        HistoryItemOut(
            id=row.id,
            query_sanitized=row.query_sanitized,
            parsed_params=ParsedSearchParams.model_validate_json(row.parsed_params_json),
            results_count=row.results_count,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_history_item(item_id: int, db: Session = Depends(get_db)) -> None:
    """Удаляет запись из истории запросов."""
    row = db.scalar(select(SearchHistory).where(SearchHistory.id == item_id))
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Запись истории не найдена",
        )
    db.delete(row)
    db.commit()
