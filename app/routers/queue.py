import re
from datetime import datetime, timedelta, timezone
from typing import List
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.clock import to_ist
from app.core.database import get_db
from app.core.deps import get_current_citizen, get_current_staff, get_current_user
from app.core.rate_limit import join_limiter
from app.models.notification import Notification
from app.models.organization import Organization
from app.models.queue_token import QueueToken, TokenStatus
from app.models.service import Counter, Service
from app.models.user import User
from app.schemas.queue import (
    ActiveQueueResponse,
    ActiveTokenDetail,
    ExtendGraceRequest,
    JoinQueueRequest,
    QueueTimelineItem,
)
from app.services.grace import extend_grace, wake_expiry_loop, wake_if_overdue
from app.services.pass_pdf import generate_pass_pdf
from app.services.token_generator import local_day_start, lock_service_queue, make_token_codes
from app.services.wait_time import calculate_wait_time_minutes
from app.ws.connection_manager import STAFF_ROOM, push_queue_update, ws_manager

router = APIRouter(prefix="/queue", tags=["Queue Management"])


WAITING_STATUSES = [TokenStatus.WAITING, TokenStatus.NEXT]


async def _load_todays_tokens(db: AsyncSession, service_ids: set[str]) -> list:
    return (await db.execute(
        select(
            QueueToken.id, QueueToken.service_id, QueueToken.user_id, QueueToken.token_code,
            QueueToken.sequence_number, QueueToken.status, QueueToken.serving_at,
        )
        .where(QueueToken.service_id.in_(service_ids), QueueToken.joined_at >= local_day_start())
        .order_by(QueueToken.sequence_number)
    )).all()


async def _load_queue_state(db: AsyncSession, service_ids: set[str]) -> tuple[list, list]:
    """Today's tokens and the active counters of these services, in two queries."""
    tokens = await _load_todays_tokens(db, service_ids)
    counters = (await db.execute(
        select(Counter).where(Counter.service_id.in_(service_ids), Counter.is_active == True)
        .order_by(Counter.counter_number)
    )).scalars().all()
    return tokens, counters


async def _build_token_detail(token: QueueToken, db: AsyncSession) -> ActiveTokenDetail:
    return _token_detail(token, *await _load_queue_state(db, {token.service_id}))


def _token_detail(token: QueueToken, all_tokens: list, all_counters: list) -> ActiveTokenDetail:
    """
    Live view of one token. Everything shown comes from today's real tokens in
    the same service: nothing is extrapolated from sequence numbers.
    """
    todays = [t for t in all_tokens if t.service_id == token.service_id]
    counters = [c for c in all_counters if c.service_id == token.service_id]

    # 1. Location based on service department
    if token.service and token.service.department:
        loc = f"{token.service.department.building_floor} · {token.service.department.hall_name}"
    elif token.organization:
        loc = token.organization.address
    else:
        loc = "Location will be announced"

    counter = token.counter or (counters[0] if counters else None)
    counter_num = counter.counter_number if counter else "TBA"

    # 2. Today's tokens in this service (queues reset daily)
    waiting = [t for t in todays if t.status in WAITING_STATUSES]
    ahead = [t for t in waiting if t.sequence_number < token.sequence_number]
    behind = [t for t in waiting if t.sequence_number > token.sequence_number][:2]
    people_ahead = len(ahead) if token.status in WAITING_STATUSES else 0

    at_counter = [t for t in todays if t.status == TokenStatus.SERVING]
    serving = max(at_counter, key=lambda t: t.serving_at.timestamp() if t.serving_at else 0, default=None)

    completed = [t for t in todays if t.status == TokenStatus.COMPLETED]
    last_completed = next((t for t in reversed(completed) if t.sequence_number < token.sequence_number), None)
    served_today = len(completed)

    # 3. Wait estimate uses the service's real number of open desks
    active_desks = len(counters) or 1
    avg_time = token.service.avg_service_time_mins if token.service else 3
    if token.status in WAITING_STATUSES:
        _, est_wait_str = calculate_wait_time_minutes(people_ahead, avg_time, active_desks)
    elif token.status == TokenStatus.SERVING:
        est_wait_str = "Your turn now"
    else:
        est_wait_str = "Report to counter"

    if serving:
        now_serving = serving.token_code
    elif served_today:
        now_serving = "Counter idle"
    else:
        now_serving = "Not started"

    if token.status in WAITING_STATUSES:
        next_str = ahead[0].token_code if ahead else token.token_code
    else:
        next_str = behind[0].token_code if behind else "—"

    # 4. Timeline: only tokens that actually exist
    you_label = {"serving": "You · at counter", "grace_period": "You · grace period"}.get(token.status.value, "You")
    timeline: List[QueueTimelineItem] = []
    if last_completed:
        timeline.append(QueueTimelineItem(token=last_completed.token_code, label="Completed", status="completed"))
    if serving and serving.id != token.id:
        timeline.append(QueueTimelineItem(token=serving.token_code, label="Now serving", status="serving"))
    if ahead and token.status in WAITING_STATUSES:
        label = "Next" if len(ahead) == 1 else f"Next · {len(ahead) - 1} more before you"
        timeline.append(QueueTimelineItem(token=ahead[0].token_code, label=label, status="next"))
    timeline.append(QueueTimelineItem(token=token.token_code, label=you_label, status="you"))
    for t in behind:
        timeline.append(QueueTimelineItem(token=t.token_code, label="Waiting", status="waiting"))

    # 5. Required documents
    doc_map = {
        "Admissions": ["Aadhaar / Government ID", "10th & 12th Grade Marksheets", "Transfer Certificate", "CivicQueue Digital Pass"],
        "Accounts": ["Student ID / Admission Slip", "Fee Challan or Bank Receipt", "CivicQueue Digital Pass"],
        "Student Section": ["Student ID Card", "Enrollment Form", "CivicQueue Digital Pass"],
        "Examination": ["Hall Ticket / Student ID", "Mark Memo Request Form", "CivicQueue Digital Pass"],
    }
    docs = doc_map.get(token.service.category if token.service else "", [
        "Government Photo ID",
        "Original Supporting Documents",
        "CivicQueue Digital Pass"
    ])

    return ActiveTokenDetail(
        id=token.id,
        tokenCode=token.token_code,
        passRefCode=token.pass_ref_code,
        serviceName=token.service.name if token.service else "Public Service",
        category=token.service.category if token.service else "General",
        orgName=token.organization.name if token.organization else "Civic College",
        counter=counter_num,
        counterLocation=loc,
        nowServing=now_serving,
        next=next_str,
        peopleAhead=people_ahead,
        estWait=est_wait_str,
        # progress towards your turn: served today out of (served + still ahead + you)
        tokensServed=served_today,
        totalTokens=served_today + people_ahead + 1,
        status=token.status.value,
        joinedAt=token.joined_at,
        timeline=timeline,
        requiredDocs=docs
    )


@router.post("/join", response_model=ActiveTokenDetail, status_code=status.HTTP_201_CREATED)
async def join_queue(
    payload: JoinQueueRequest,
    current_user: User = Depends(get_current_citizen),
    db: AsyncSession = Depends(get_db)
):
    """
    User joins a service queue. Generates sequential token, CQ reference code,
    calculates wait times, creates notification, and broadcasts real-time event.
    """
    # Fetch service with org and department
    service_query = (
        select(Service)
        .options(joinedload(Service.organization), joinedload(Service.department), joinedload(Service.counters))
        .where(Service.id == payload.serviceId, Service.is_active == True)
    )
    service = (await db.execute(service_query)).unique().scalar_one_or_none()
    if not service:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found")

    # Joins for one service run one at a time from here until commit, so token
    # numbers stay unique and the one-token-per-person check cannot be raced.
    await lock_service_queue(db, service.id)
    todays = await _load_todays_tokens(db, {service.id})
    counters = sorted((c for c in service.counters if c.is_active), key=lambda c: c.counter_number)

    # One live token per person per service, so a single account cannot flood a queue.
    existing = next(
        (t.token_code for t in todays if t.user_id == current_user.id and t.status in ACTIVE_STATUSES), None
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"You already hold token {existing} for this service today.",
        )
    join_limiter.check(current_user.id)  # after the check above, so only new tokens count

    seq_num = max((t.sequence_number for t in todays), default=0) + 1
    token_code, pass_ref = make_token_codes(service.token_prefix, seq_num)
    people_ahead = sum(t.status in WAITING_STATUSES for t in todays)
    est_mins, _ = calculate_wait_time_minutes(people_ahead, service.avg_service_time_mins, len(counters) or 1)
    counter = counters[0] if counters else None

    # Create QueueToken
    token = QueueToken(
        organization_id=service.organization_id,
        service_id=service.id,
        user_id=current_user.id,
        counter_id=counter.id if counter else None,
        # Relations set here so the response needs no second fetch
        organization=service.organization,
        service=service,
        counter=counter,
        token_code=token_code,
        sequence_number=seq_num,
        pass_ref_code=pass_ref,
        status=TokenStatus.WAITING,
        est_wait_minutes=est_mins
    )
    db.add(token)

    # Create Initial Notification
    notif = Notification(
        user_id=current_user.id,
        title=f"Your token {token_code} has been generated.",
        body=f"{service.name} at {service.organization.name} is ready to track.",
        icon_name="Ticket",
        tone="brown"
    )
    db.add(notif)
    await db.commit()

    # Broadcast WebSocket update to room
    await ws_manager.broadcast_to_service(STAFF_ROOM, {
        "event": "QUEUE_JOINED",
        "tokenCode": token_code,
        "serviceId": service.id,
        "peopleWaiting": people_ahead + 1
    })

    return _token_detail(token, todays, counters)


@router.get("/active", response_model=ActiveQueueResponse)
async def get_active_queue(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Returns the user's current live queue tokens and timelines."""
    tokens_query = (
        select(QueueToken)
        .options(
            joinedload(QueueToken.service).joinedload(Service.department),
            joinedload(QueueToken.organization),
            joinedload(QueueToken.counter)
        )
        .where(
            QueueToken.user_id == current_user.id,
            QueueToken.status.in_([TokenStatus.WAITING, TokenStatus.NEXT, TokenStatus.SERVING, TokenStatus.GRACE_PERIOD])
        )
        .order_by(desc(QueueToken.joined_at))
    )
    tokens = (await db.execute(tokens_query)).scalars().all()

    if not tokens:
        return ActiveQueueResponse(hasActiveToken=False, token=None, activeTokens=[])

    wake_if_overdue(tokens)
    todays, counters = await _load_queue_state(db, {t.service_id for t in tokens})
    active_details = [_token_detail(t, todays, counters) for t in tokens]

    return ActiveQueueResponse(
        hasActiveToken=True,
        token=active_details[0],
        activeTokens=active_details
    )


@router.post("/{token_id}/extend-grace")
async def extend_grace_period(
    token_id: str,
    payload: ExtendGraceRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Extends the grace window of a token that was called while the holder was away."""
    # Row lock: the expiry job may be cancelling this very token right now.
    token = await db.get(QueueToken, token_id, with_for_update=True)
    if not token or token.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Token not found")
    try:
        new_expiry = extend_grace(token, payload.minutes)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    await db.commit()
    wake_expiry_loop()

    return {
        "message": f"Grace period extended until {to_ist(new_expiry).strftime('%I:%M %p')}",
        "status": "grace_period",
        "graceExpiry": new_expiry.isoformat(),
    }


ACTIVE_STATUSES = [TokenStatus.WAITING, TokenStatus.NEXT, TokenStatus.SERVING, TokenStatus.GRACE_PERIOD]


@router.post("/{token_id}/cancel")
async def cancel_token(
    token_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Cancels an active queue reservation."""
    token = await db.get(QueueToken, token_id)
    if not token or token.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Token not found")
    if token.status not in ACTIVE_STATUSES:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Token is already {token.status.value}")

    token.status = TokenStatus.CANCELLED
    token.completed_at = datetime.now(timezone.utc)
    await db.commit()

    # People behind this token moved up a place
    await push_queue_update(db, token.service_id, {
        "event": "QUEUE_UPDATED", "serviceId": token.service_id, "tokenCode": token.token_code,
    }, exclude_user_id=current_user.id)

    return {"message": "Token cancelled successfully", "status": "cancelled"}


PASS_REF_PATTERN = re.compile(r"CQ-\d{4}-\d{4}-\d{4}")


@router.get("/verify/{scanned:path}")
async def verify_pass(
    scanned: str,
    staff: User = Depends(get_current_staff),
    db: AsyncSession = Depends(get_db)
):
    """
    Counter-side pass verification. Accepts a bare reference (CQ-1234-5678-2026) or
    anything a pass QR encodes (https://civicqueue.in/verify/CQ-... or CIVICQUEUE:A-025:CQ-...:04).
    """
    match = PASS_REF_PATTERN.search(scanned)
    if not match:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No CivicQueue pass reference found in scan")

    token = (await db.execute(
        select(QueueToken)
        .options(joinedload(QueueToken.service), joinedload(QueueToken.user), joinedload(QueueToken.counter))
        .where(QueueToken.pass_ref_code == match.group(0))
    )).scalar_one_or_none()
    if not token:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pass not found — it may be forged or mistyped")

    is_today = token.joined_at is not None and token.joined_at >= local_day_start()
    valid = token.status in ACTIVE_STATUSES and is_today

    if not is_today:
        reason = "Pass was issued on a different day"
    elif not valid:
        reason = f"Token is {token.status.value}"
    else:
        reason = "Valid pass"

    return {
        "valid": valid,
        "reason": reason,
        "id": token.id,
        "tokenCode": token.token_code,
        "passRefCode": token.pass_ref_code,
        "status": token.status.value,
        "serviceId": token.service_id,
        "serviceName": token.service.name if token.service else None,
        "holderName": token.user.name if token.user else None,
        "counter": token.counter.counter_number if token.counter else None,
        "joinedAt": token.joined_at.isoformat() if token.joined_at else None,
    }


@router.get("/{token_id}/pass.pdf")
async def download_pass_pdf(
    token_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Generates and streams a PDF digital pass with QR code."""
    token_query = (
        select(QueueToken)
        .options(
            joinedload(QueueToken.service),
            joinedload(QueueToken.organization),
            joinedload(QueueToken.counter),
        )
        .where(QueueToken.id == token_id, QueueToken.user_id == current_user.id)
    )
    token = (await db.execute(token_query)).scalar_one_or_none()
    if not token:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Token not found")
    # The PDF states "Valid for Today", so only issue it while that is true.
    if token.status not in ACTIVE_STATUSES or token.joined_at < local_day_start():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This pass is no longer valid")

    pdf_bytes = generate_pass_pdf(
        token_code=token.token_code,
        pass_ref_code=token.pass_ref_code,
        service_name=token.service.name,
        org_name=token.organization.name,
        counter_num=token.counter.counter_number if token.counter else "—",
        user_name=current_user.name
    )

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="Pass_{token.token_code}.pdf"'}
    )
