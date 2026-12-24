from datetime import datetime, timezone
from typing import Any, Dict, Optional
from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, Request
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.clock import now_ist
from app.core.database import get_db
from app.core.deps import get_current_user_optional
from app.core.rate_limit import chat_limiter, client_ip, copilot_limiter
from app.models.chat import ChatMessage, ChatMode, ChatSender
from app.models.queue_token import QueueToken
from app.models.service import Service
from app.models.user import User
from app.routers.queue import ACTIVE_STATUSES, _build_token_detail
from app.schemas.support import ChatMessageCreate, ChatMessageResponse
from app.services.rag import generate_ai_copilot_response
from app.services.token_generator import local_day_start

router = APIRouter(tags=["AI Copilot & Live Chat"])


class AiQueryRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    activeTokenId: Optional[str] = Field(default=None, max_length=64)


class AiActionItem(BaseModel):
    label: str
    page: str


class AiQueryResponse(BaseModel):
    text: str
    action: Optional[AiActionItem] = None


async def _live_token_context(user: Optional[User], db: AsyncSession) -> Dict[str, Any]:
    """The caller's own newest active token, as the queue page shows it. Empty if none."""
    if not user:
        return {}
    token = (await db.execute(
        select(QueueToken)
        .options(
            joinedload(QueueToken.service).joinedload(Service.department),
            joinedload(QueueToken.organization),
            joinedload(QueueToken.counter),
        )
        .where(
            QueueToken.user_id == user.id,
            QueueToken.status.in_(ACTIVE_STATUSES),
            QueueToken.joined_at >= local_day_start(),
        )
        .order_by(desc(QueueToken.joined_at))
        .limit(1)
    )).scalars().first()
    if not token:
        return {}
    d = await _build_token_detail(token, db)
    return {
        "active_token": d.tokenCode,
        "service_name": d.serviceName,
        "counter": d.counter,
        "location": d.counterLocation,
        "now_serving": d.nowServing,
        "people_ahead": d.peopleAhead,
        "est_wait": d.estWait,
    }


@router.post("/ai/copilot-query", response_model=AiQueryResponse)
async def query_ai_copilot(
    payload: AiQueryRequest,
    request: Request,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: AsyncSession = Depends(get_db)
):
    """
    Queries CivicAI Copilot with dynamic RAG context:
    Retrieves active user token state, department guidelines, and knowledge base.
    """
    # Each call can reach the paid Gemini API, so cap it per user (or per IP for guests).
    copilot_limiter.check(current_user.id if current_user else f"ip|{client_ip(request)}")

    user_context = await _live_token_context(current_user, db)
    result = await generate_ai_copilot_response(db, payload.query, user_context)

    action_model = None
    if result.get("action"):
        action_model = AiActionItem(
            label=result["action"]["label"],
            page=result["action"]["page"]
        )

    return AiQueryResponse(
        text=result["text"],
        action=action_model
    )


@router.post("/chat/send", response_model=ChatMessageResponse)
async def send_chat_message(
    payload: ChatMessageCreate,
    request: Request,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: AsyncSession = Depends(get_db)
):
    """
    Sends a message to the Live Support Chat (Agent or AI Mode).
    Stores conversation history and returns immediate contextual reply.
    """
    chat_limiter.check(current_user.id if current_user else f"ip|{client_ip(request)}")
    time_str = now_ist().strftime("%I:%M %p")

    # Save user message to database
    if current_user:
        user_msg = ChatMessage(
            user_id=current_user.id,
            session_id=payload.sessionId or "default",
            mode=ChatMode.AGENT if payload.mode == "agent" else ChatMode.AI,
            sender=ChatSender.USER,
            message=payload.text
        )
        db.add(user_msg)
        await db.commit()

    if payload.mode == "agent":
        # No staff chat exists yet, so say so rather than pretend to be a person.
        sender_role = "agent"
        reply = "Live staff chat is not available yet. Please raise a support ticket or ask at the help desk."
    else:
        sender_role = "ai"
        copilot_limiter.check(current_user.id if current_user else f"ip|{client_ip(request)}")
        context = await _live_token_context(current_user, db)
        reply = (await generate_ai_copilot_response(db, payload.text, context))["text"]

    return ChatMessageResponse(
        sender=sender_role,
        text=reply,
        time=time_str
    )
