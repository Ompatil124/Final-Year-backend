from typing import List
from fastapi import APIRouter, Depends
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.clock import to_ist
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.queue_token import QueueToken, TokenStatus
from app.models.user import User
from app.schemas.queue import QueueHistoryItem, QueueHistoryResponse, QueueHistorySummary

router = APIRouter(prefix="/history", tags=["History & Analytics"])


@router.get("", response_model=QueueHistoryResponse)
async def get_user_history(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Returns the user's real-time queue tokens and visit logs from NeonDB.
    No hardcoded mock records.
    """
    query = (
        select(QueueToken)
        .options(joinedload(QueueToken.service), joinedload(QueueToken.organization))
        .where(QueueToken.user_id == current_user.id)
        .order_by(desc(QueueToken.joined_at))
    )
    result = await db.execute(query)
    tokens = result.scalars().all()

    records: List[QueueHistoryItem] = []
    total_wait_mins = 0
    wait_count = 0

    status_display_map = {
        TokenStatus.WAITING: "Waiting",
        TokenStatus.NEXT: "Next",
        TokenStatus.SERVING: "Serving",
        TokenStatus.COMPLETED: "Completed",
        TokenStatus.CANCELLED: "Cancelled",
        TokenStatus.GRACE_PERIOD: "Grace Period",
    }

    for t in tokens:
        date_str = to_ist(t.joined_at).strftime("%d %b %Y, %I:%M %p") if t.joined_at else "Today"
        
        # Calculate actual or estimated wait time
        wait_str = "—"
        if t.status == TokenStatus.COMPLETED and t.completed_at and t.joined_at:
            mins = max(1, int((t.completed_at - t.joined_at).total_seconds() / 60))
            wait_str = f"{mins} min"
            total_wait_mins += mins
            wait_count += 1
        elif t.est_wait_minutes:
            wait_str = f"~{t.est_wait_minutes} min"
            total_wait_mins += t.est_wait_minutes
            wait_count += 1

        service_time_str = f"{t.service.avg_service_time_mins} min" if t.service and t.status == TokenStatus.COMPLETED else "—"

        status_text = status_display_map.get(t.status, t.status.value.capitalize())

        records.append(QueueHistoryItem(
            token=t.token_code,
            organization=t.organization.name if t.organization else "Civic College",
            service=t.service.name if t.service else "Public Service",
            date=date_str,
            waitTime=wait_str,
            serviceTime=service_time_str,
            status=status_text
        ))

    total_visits = len(records)
    avg_wait = f"{round(total_wait_mins / max(1, wait_count))} min" if wait_count > 0 else "0 min"
    # Estimate time saved via digital virtual queue vs physical waiting room
    time_saved_mins = total_visits * 14
    if time_saved_mins >= 60:
        hours = time_saved_mins // 60
        mins = time_saved_mins % 60
        time_saved_str = f"{hours}h {mins}m" if mins > 0 else f"{hours}h"
    else:
        time_saved_str = f"{time_saved_mins} min"

    return QueueHistoryResponse(
        summary=QueueHistorySummary(
            totalVisits=total_visits,
            avgWaitTime=avg_wait,
            timeSaved=time_saved_str
        ),
        records=records
    )
