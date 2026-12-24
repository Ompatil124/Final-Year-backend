from datetime import datetime, timedelta, timezone
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, joinedload

from app.core.database import get_db
from app.core.deps import get_current_admin, get_current_staff, get_current_user
from app.models.notification import Notification
from app.models.organization import Organization
from app.models.queue_token import QueueToken, TokenStatus
from app.models.service import Counter, Service
from app.models.user import User, UserRole
from app.schemas.admin import (
    CallNextRequest,
    CallNextResponse,
    CounterCreate,
    CounterItem,
    AdminMetricsResponse,
    MetricItem,
)
from app.services.grace import REPORT_WINDOW_MINS, start_grace, wake_expiry_loop, wake_if_overdue
from app.services.push import push_to_user
from app.services.token_generator import local_day_start
from app.services.wait_time import calculate_queue_velocity
from app.ws.connection_manager import push_queue_update, ws_manager

router = APIRouter(prefix="/admin", tags=["Admin Command Center"])


@router.get("/metrics", response_model=AdminMetricsResponse)
@router.get("/command-center", response_model=AdminMetricsResponse)
async def get_command_center_metrics(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Aggregate counts only (no personal data), so any signed-in user may read them:
    the student dashboard's crowd/wait strip uses this too.
    Returns real-time queue intelligence metrics directly queried from NeonDB:
    visitors, waiting count, completed tokens, active queues, average wait, and counter utilization.
    """
    # Every count in one query: each round trip to the database costs ~0.25 s.
    today = QueueToken.joined_at >= local_day_start()
    count_where = lambda *cond: func.count(QueueToken.id).filter(*cond)
    token_counts = (await db.execute(
        select(
            count_where(today, QueueToken.status.in_([TokenStatus.WAITING, TokenStatus.NEXT])),
            count_where(today, QueueToken.status == TokenStatus.SERVING),
            count_where(today, QueueToken.status == TokenStatus.COMPLETED),
            count_where(
                QueueToken.status == TokenStatus.COMPLETED,
                QueueToken.completed_at >= datetime.now(timezone.utc) - timedelta(minutes=30),
            ),
            func.count(func.distinct(QueueToken.service_id)).filter(
                today, QueueToken.status.in_([TokenStatus.WAITING, TokenStatus.NEXT, TokenStatus.SERVING])
            ),
            select(func.count(Service.id)).where(Service.is_active == True).scalar_subquery(),
            select(func.count(Counter.id)).where(Counter.is_active == True).scalar_subquery(),
            select(func.count(Counter.id)).scalar_subquery(),
        ).select_from(QueueToken)
    )).one()
    (
        total_waiting, total_serving, total_completed, completed_last_30m, active_queues_count,
        total_services, active_counters, total_counters,
    ) = (int(v or 0) for v in token_counts)
    total_visitors = total_waiting + total_serving + total_completed

    if total_counters == 0:
        total_counters = max(1, active_counters)
    if active_counters == 0 and total_counters > 0:
        active_counters = min(1, total_counters)

    util_pct = int((active_counters / max(1, total_counters)) * 100)
    avg_wait_minutes = total_waiting * 3
    avg_wait_str = f"{avg_wait_minutes} min" if avg_wait_minutes > 0 else "0 min"

    crowd_pct = min(100, int((total_waiting / max(1, active_counters * 4)) * 100)) if total_waiting > 0 else 0
    crowd_level_str = f"{crowd_pct}%"

    metrics_list = [
        MetricItem(label="Total visitors", value=str(total_visitors), change=f"+{total_visitors} today" if total_visitors > 0 else "0 today"),
        MetricItem(label="Waiting now", value=str(total_waiting), change=f"{total_waiting} in queue"),
        MetricItem(label="Completed", value=str(total_completed), change=f"{total_completed} served"),
        MetricItem(label="Active queues", value=str(active_queues_count if active_queues_count > 0 else total_services), change=f"{active_queues_count} active now"),
        MetricItem(label="Average wait", value=avg_wait_str, change="Live estimate"),
        MetricItem(label="Active counters", value=f"{active_counters} / {total_counters}", change=f"{util_pct}% active"),
    ]

    return AdminMetricsResponse(
        totalVisitors=str(total_visitors),
        totalVisitorsChange=f"+{total_visitors} today" if total_visitors > 0 else "0 today",
        waitingNow=str(total_waiting),
        waitingNowChange=f"{total_waiting} in queue",
        completedToday=str(total_completed),
        completedChange=f"{total_completed} served",
        activeQueues=str(active_queues_count if active_queues_count > 0 else total_services),
        activeQueuesChange=f"{active_queues_count} active now",
        averageWaitTime=avg_wait_str,
        averageWaitChange="Live estimate",
        activeCounters=f"{active_counters} / {total_counters}",
        activeCountersUtil=f"{util_pct}% utilized",
        crowdLevel=crowd_level_str,
        operatingStatus="Operating normally",
        queueVelocity=calculate_queue_velocity(completed_last_30m),
        peakPeriod="11:00 AM – 1:00 PM",
        metrics=metrics_list
    )


@router.get("/waiting-tokens", response_model=List[dict])
async def get_waiting_tokens(
    current_user: User = Depends(get_current_staff),
    db: AsyncSession = Depends(get_db)
):
    """
    Returns the real-time list of all tokens currently waiting in queue across all desks.
    """
    query = (
        select(QueueToken)
        .options(joinedload(QueueToken.service), joinedload(QueueToken.user))
        .where(
            QueueToken.joined_at >= local_day_start(),
            QueueToken.status.in_([TokenStatus.WAITING, TokenStatus.NEXT, TokenStatus.GRACE_PERIOD]),
        )
        .order_by(QueueToken.joined_at.asc(), QueueToken.sequence_number.asc())
    )
    res = await db.execute(query)
    tokens = res.scalars().all()
    wake_if_overdue(tokens)

    result = []
    for t in tokens:
        result.append({
            "id": t.id,
            "tokenCode": t.token_code,
            "sequenceNumber": t.sequence_number,
            "serviceId": t.service_id,
            "serviceName": t.service.name if t.service else "General Service",
            "userName": t.user.name if t.user else "Citizen",
            "status": t.status.value if hasattr(t.status, "value") else str(t.status),
            "joinedAt": t.joined_at.isoformat() if t.joined_at else "",
            "estWaitMinutes": t.est_wait_minutes or 5,
            "graceExpiry": t.grace_expiry.isoformat() if t.grace_expiry else None,
        })
    return result


async def _lock_counter(db: AsyncSession, id_or_number: Optional[str], user: User) -> Counter:
    """Finds the counter (or the caller's own one) and row-locks it until commit."""
    query = select(Counter).where(Counter.is_active == True).order_by(Counter.counter_number).limit(1)
    if id_or_number:
        query = query.where((Counter.id == id_or_number) | (Counter.counter_number == id_or_number))
    else:
        query = query.where(Counter.operator_id == user.id)
    counter = (await db.execute(query.with_for_update())).scalars().first()
    if not counter:
        if id_or_number:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Counter not found")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Choose your counter first")
    return counter


@router.get("/counters", response_model=List[CounterItem])
async def list_counters(
    current_user: User = Depends(get_current_staff),
    db: AsyncSession = Depends(get_db)
):
    """Active counters, who operates each one and whom it is serving."""
    operator, holder, token_service = aliased(User), aliased(User), aliased(Service)
    rows = (await db.execute(
        select(Counter, Service.name, operator.name, QueueToken.id, QueueToken.token_code, holder.name, token_service.name)
        .outerjoin(Service, Service.id == Counter.service_id)
        .outerjoin(operator, operator.id == Counter.operator_id)
        .outerjoin(QueueToken, (QueueToken.id == Counter.current_token_id) & (QueueToken.status == TokenStatus.SERVING))
        .outerjoin(holder, holder.id == QueueToken.user_id)
        .outerjoin(token_service, token_service.id == QueueToken.service_id)
        .where(Counter.is_active == True)
        .order_by(Counter.counter_number)
    )).all()
    return [
        CounterItem(
            id=c.id, counterNumber=c.counter_number, serviceId=c.service_id, serviceName=svc,
            operatorName=op, isMine=c.operator_id == current_user.id,
            servingTokenId=tid, servingTokenCode=code, servingUserName=who, servingServiceName=tsvc,
        )
        for c, svc, op, tid, code, who, tsvc in rows
    ]


@router.post("/counters", response_model=CounterItem, status_code=status.HTTP_201_CREATED)
async def create_counter(
    payload: CounterCreate,
    current_user: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db)
):
    """Administrator adds a counter for a service."""
    service = await db.get(Service, payload.serviceId)
    if not service:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found")
    # Lock the organization row so two identical requests cannot both pass the check
    await db.execute(select(Organization.id).where(Organization.id == service.organization_id).with_for_update())
    taken = (await db.execute(select(Counter.id).where(
        Counter.organization_id == service.organization_id, Counter.counter_number == payload.counterNumber
    ).limit(1))).scalar_one_or_none()
    if taken:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Counter {payload.counterNumber} already exists")
    counter = Counter(
        organization_id=service.organization_id, department_id=service.department_id,
        service_id=service.id, counter_number=payload.counterNumber, is_active=True,
    )
    db.add(counter)
    await db.commit()
    return CounterItem(id=counter.id, counterNumber=counter.counter_number, serviceId=service.id, serviceName=service.name)


@router.post("/counters/{counter_id}/release", response_model=CallNextResponse)
async def release_counter(
    counter_id: str,
    current_user: User = Depends(get_current_staff),
    db: AsyncSession = Depends(get_db)
):
    """
    End of a shift: finish the token being served and free the counter for a colleague.
    Only its operator may do this, or an administrator if the operator has left.
    """
    counter = await _lock_counter(db, counter_id, current_user)
    if counter.operator_id != current_user.id and current_user.role != UserRole.ADMINISTRATOR:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only its operator or an administrator can free this counter")
    token = await db.get(QueueToken, counter.current_token_id) if counter.current_token_id else None
    served = token if token and token.status == TokenStatus.SERVING else None
    if served:
        served.status = TokenStatus.COMPLETED
        served.completed_at = datetime.now(timezone.utc)
    counter.current_token_id = None
    counter.operator_id = None
    await db.commit()
    if served:
        await push_queue_update(db, served.service_id, {"event": "QUEUE_UPDATED", "serviceId": served.service_id})
    return CallNextResponse(message=f"Counter {counter.counter_number} is free", counterNumber=counter.counter_number)


@router.post("/queue/advance", response_model=CallNextResponse)
@router.post("/counter/call-next", response_model=CallNextResponse)
async def call_next_token(
    payload: Optional[CallNextRequest] = None,
    current_user: User = Depends(get_current_staff),
    db: AsyncSession = Depends(get_db)
):
    """
    Counter operator / Admin calls the next token in line.
    - The caller works at one counter: counterId, or the counter they already operate.
    - tokenId calls that specific token.
    - serviceId calls the next token of that service only; without it, the oldest of any service.
    - The token being served at this counter is marked COMPLETED.
    - Dispatches instant user notification & WebSocket broadcast.
    """
    counter_id_input = payload.counterId.strip() if payload and payload.counterId else None
    service_id_input = payload.serviceId.strip() if payload and payload.serviceId and payload.serviceId.strip() not in ["", "all"] else None
    token_id_input = payload.tokenId.strip() if payload and payload.tokenId and payload.tokenId.strip() else None

    counter = await _lock_counter(db, counter_id_input, current_user)
    counter_num = counter.counter_number
    prev_token = await db.get(QueueToken, counter.current_token_id) if counter.current_token_id else None
    if prev_token and prev_token.status != TokenStatus.SERVING:
        prev_token = None

    if prev_token and counter.operator_id and counter.operator_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Counter {counter_num} is serving {prev_token.token_code} for another staff member. Choose your own counter.",
        )
    counter.operator_id = current_user.id

    # skip_locked: if a colleague is calling a token at this very moment, take the
    # following one, so the same person is never called to two counters.
    pick = (
        select(QueueToken)
        .options(joinedload(QueueToken.service), joinedload(QueueToken.user))
        .where(QueueToken.joined_at >= local_day_start())
        .order_by(QueueToken.joined_at.asc(), QueueToken.sequence_number.asc())
        .limit(1)
        .with_for_update(of=QueueToken, skip_locked=True)
    )
    if token_id_input:
        pick = pick.where(
            (QueueToken.id == token_id_input) | (QueueToken.token_code == token_id_input),
            QueueToken.status.in_([TokenStatus.WAITING, TokenStatus.NEXT, TokenStatus.GRACE_PERIOD]),
        )
    else:
        pick = pick.where(QueueToken.status.in_([TokenStatus.WAITING, TokenStatus.NEXT]))
        if service_id_input:
            pick = pick.where(QueueToken.service_id == service_id_input)
    next_token = (await db.execute(pick)).scalars().first()
    if token_id_input and not next_token:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="That token is no longer waiting")

    prev_service_id = None
    if prev_token:
        prev_token.status = TokenStatus.COMPLETED
        prev_token.completed_at = datetime.now(timezone.utc)
        prev_service_id = prev_token.service_id

    if not next_token:
        counter.current_token_id = None
        await db.commit()
        if prev_service_id:
            await push_queue_update(db, prev_service_id, {"event": "QUEUE_UPDATED", "serviceId": prev_service_id})
        return CallNextResponse(
            message="No tokens waiting for this service" if service_id_input else "No more tokens waiting in queue",
            counterNumber=counter_num
        )

    # Update token state to SERVING
    next_token.status = TokenStatus.SERVING
    next_token.called_at = datetime.now(timezone.utc)
    next_token.serving_at = datetime.now(timezone.utc)
    next_token.counter_id = counter.id
    next_token.grace_expiry = None
    counter.current_token_id = next_token.id

    svc_name = next_token.service.name if next_token.service else "Service"
    user_name = next_token.user.name if next_token.user else "Citizen"

    # Create push notification for user
    notif = Notification(
        user_id=next_token.user_id,
        title="You're next!",
        body=f"Please proceed towards Counter {counter_num} immediately for {svc_name} (Token {next_token.token_code}).",
        icon_name="Zap",
        tone="amber"
    )
    db.add(notif)
    await db.commit()

    # Push to the users waiting in the affected service(s) and to the staff room
    prefix = next_token.service.token_prefix if next_token.service else "A"
    advanced = {
        "event": "QUEUE_ADVANCED",
        "counter": counter_num,
        "nowServing": next_token.token_code,
        "service": svc_name,
        "serviceId": next_token.service_id,
        "next": f"{prefix}-{(next_token.sequence_number + 1):03d}",
        "timestamp": datetime.now(timezone.utc).isoformat()
    }
    await push_queue_update(db, next_token.service_id, advanced, exclude_user_id=next_token.user_id)
    if prev_service_id and prev_service_id != next_token.service_id:
        await push_queue_update(db, prev_service_id, {**advanced, "serviceId": prev_service_id})

    await ws_manager.send_personal_message({
        "event": "TOKEN_CALLED_YOUR_TURN",
        "tokenId": next_token.id,
        "tokenCode": next_token.token_code,
        "counter": counter_num,
        "service": svc_name,
        "message": f"Please proceed towards Counter {counter_num} now!"
    }, user_id=next_token.user_id)
    push_to_user(next_token.user_id, f"It's your turn! Token {next_token.token_code}",
                 f"Go to Counter {counter_num} now for {svc_name}.", tag=next_token.id)

    return CallNextResponse(
        message=f"Called {next_token.token_code} ({svc_name}) for {user_name} to Counter {counter_num}",
        calledToken=next_token.token_code,
        tokenId=next_token.id,
        tokenCode=next_token.token_code,
        counterNumber=counter_num,
        serviceName=svc_name,
        userName=user_name
    )



@router.post("/tokens/{token_id}/no-show", response_model=CallNextResponse)
async def mark_no_show(
    token_id: str,
    current_user: User = Depends(get_current_staff),
    db: AsyncSession = Depends(get_db)
):
    """
    The called citizen is not at the counter: move the token to GRACE_PERIOD.
    They get REPORT_WINDOW_MINS to arrive (extendable once); the expiry
    loop in services/grace.py cancels it when the window runs out.
    """
    token = (await db.execute(
        select(QueueToken).options(joinedload(QueueToken.service), joinedload(QueueToken.counter))
        .where(QueueToken.id == token_id)
    )).scalar_one_or_none()
    if not token or token.status != TokenStatus.SERVING:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only the token currently being served can be marked absent")

    start_grace(token)
    counter_num = token.counter.counter_number if token.counter else "—"
    if token.counter and token.counter.current_token_id == token.id:
        token.counter.current_token_id = None

    db.add(Notification(
        user_id=token.user_id,
        title=f"Token {token.token_code} was called — you were not at the counter.",
        body=f"Report to Counter {counter_num} within {REPORT_WINDOW_MINS} minutes or extend your grace period once.",
        icon_name="Clock3",
        tone="amber",
    ))
    await db.commit()
    wake_expiry_loop()

    await ws_manager.send_personal_message({
        "event": "TOKEN_GRACE",
        "tokenId": token.id,
        "tokenCode": token.token_code,
        "counter": counter_num,
        "graceExpiry": token.grace_expiry.isoformat(),
        "message": f"You missed your call! Reach Counter {counter_num} within {REPORT_WINDOW_MINS} min.",
    }, token.user_id)
    push_to_user(token.user_id, f"You missed your call! Token {token.token_code}",
                 f"Reach Counter {counter_num} within {REPORT_WINDOW_MINS} minutes, or open the site to extend.", tag=token.id)
    await push_queue_update(db, token.service_id, {"event": "QUEUE_UPDATED", "serviceId": token.service_id},
                            exclude_user_id=token.user_id)

    return CallNextResponse(
        message=f"{token.token_code} marked absent — {REPORT_WINDOW_MINS} min grace started",
        calledToken=token.token_code,
        tokenId=token.id,
        tokenCode=token.token_code,
        counterNumber=counter_num,
        serviceName=token.service.name if token.service else None,
    )
