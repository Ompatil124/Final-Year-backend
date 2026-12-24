import secrets
from typing import List
from fastapi import APIRouter, Depends, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.rate_limit import support_limiter
from app.models.chat import ChatMessage, ChatMode, ChatSender
from app.models.knowledge_base import KnowledgeBaseItem
from app.models.support import Complaint, ComplaintCategory, SupportTicket, TicketCategory
from app.models.user import User
from app.schemas.support import (
    ChatMessageCreate,
    ChatMessageResponse,
    ComplaintCreate,
    ComplaintResponse,
    FAQResponse,
    SupportTicketCreate,
    SupportTicketResponse,
)

router = APIRouter(prefix="/support", tags=["Help, Support & Feedback"])

# No 0/O/1/I, so references read back cleanly over the phone.
_REF_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def _random_ref(length: int = 8) -> str:
    """8 characters from 32 symbols: about 10^12 values, so unique-column clashes are negligible."""
    return "".join(secrets.choice(_REF_ALPHABET) for _ in range(length))


@router.post("/tickets", response_model=SupportTicketResponse, status_code=status.HTTP_201_CREATED)
async def create_support_ticket(
    payload: SupportTicketCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Submits a queue delay or kiosk technical support ticket."""
    support_limiter.check(f"ticket|{current_user.id}")
    ticket_ref = f"#CQ-{_random_ref()}"
    
    # Map issueType string to Enum safely
    category = TicketCategory.COUNTER_DELAY
    for cat in TicketCategory:
        if cat.value.lower() in payload.issueType.lower():
            category = cat
            break

    ticket = SupportTicket(
        ticket_ref=ticket_ref,
        user_id=current_user.id,
        issue_type=category,
        description=payload.details,
        status="OPEN"
    )
    db.add(ticket)
    await db.commit()

    return SupportTicketResponse(
        ticketRef=ticket_ref,
        message=f"Ticket {ticket_ref} submitted! Support team notified."
    )


@router.post("/complaints", response_model=ComplaintResponse, status_code=status.HTTP_201_CREATED)
async def file_complaint(
    payload: ComplaintCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Files a formal grievance / service desk conduct complaint."""
    support_limiter.check(f"complaint|{current_user.id}")
    comp_ref = f"#CQ-COMP-{_random_ref()}"

    category = ComplaintCategory.STAFF_CONDUCT
    for cat in ComplaintCategory:
        if cat.value.lower() in payload.category.lower():
            category = cat
            break

    complaint = Complaint(
        complaint_ref=comp_ref,
        user_id=current_user.id,
        category=category,
        description=payload.details,
        status="PENDING"
    )
    db.add(complaint)
    await db.commit()

    return ComplaintResponse(
        complaintRef=comp_ref,
        message=f"Complaint logged under Ref {comp_ref}."
    )


@router.get("/faqs", response_model=List[FAQResponse])
async def get_faqs(db: AsyncSession = Depends(get_db)):
    """Returns dynamic FAQ list for the accordion view."""
    query = select(KnowledgeBaseItem)
    result = await db.execute(query)
    items = result.scalars().all()

    if not items:
        # Return standard default FAQs
        return [
            FAQResponse(
                id="faq-1",
                q="What should I do if my token is called while I am away?",
                a='If your token is called and you do not report within 3 minutes, your token status moves to "Grace Period". You can request a 5-minute extension directly from the Live Queue page or re-verify at Counter 01.'
            ),
            FAQResponse(
                id="faq-2",
                q="How does real-time queue estimation work?",
                a="CivicQueue uses live velocity tracking across active counters, historical processing averages, and real-time visitor movement to compute dynamic wait estimates."
            ),
            FAQResponse(
                id="faq-3",
                q="Can I transfer my Digital Pass to another department?",
                a="Token transfers require counter staff authorization. If you were routed to the wrong department, ask Counter 04 to re-route your digital pass."
            ),
            FAQResponse(
                id="faq-4",
                q="How do I download or print my Digital Pass?",
                a='Go to the "Digital Pass" section in the main menu, click "More options" or the three dots (...) on your pass card, and choose "Download Pass PDF".'
            )
        ]

    return [FAQResponse(id=item.id, q=item.question, a=item.answer) for item in items]
