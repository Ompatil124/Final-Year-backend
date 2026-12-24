import enum
import uuid
from datetime import datetime, timezone
from sqlalchemy import DateTime, Enum, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class TicketCategory(str, enum.Enum):
    COUNTER_DELAY = "Counter Delay"
    KIOSK_ERROR = "Kiosk Error"
    MISSED_TOKEN = "Missed Token"
    WRONG_DEPARTMENT = "Wrong Department"


class ComplaintCategory(str, enum.Enum):
    STAFF_CONDUCT = "Service Desk Conduct"
    ACCESSIBILITY = "Accessibility Support"
    PRIVACY = "Privacy Concern"
    FACILITY = "Facility Conditions"


class SupportTicket(Base):
    __tablename__ = "support_tickets"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4())
    )
    ticket_ref: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True) # e.g. #CQ-8942
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    issue_type: Mapped[TicketCategory] = mapped_column(
        Enum(TicketCategory, values_callable=lambda x: [e.value for e in x]),
        nullable=False
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="OPEN")

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc)
    )

    # Relationships
    user = relationship("User", back_populates="support_tickets")


class Complaint(Base):
    __tablename__ = "complaints"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4())
    )
    complaint_ref: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True) # e.g. #CQ-COMP-104
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    category: Mapped[ComplaintCategory] = mapped_column(
        Enum(ComplaintCategory, values_callable=lambda x: [e.value for e in x]),
        nullable=False
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="PENDING")

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc)
    )

    # Relationships
    user = relationship("User", back_populates="complaints")
