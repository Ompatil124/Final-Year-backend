import enum
import uuid
from datetime import datetime, timezone
from sqlalchemy import DateTime, Enum, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class TokenStatus(str, enum.Enum):
    WAITING = "waiting"
    NEXT = "next"
    SERVING = "serving"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    GRACE_PERIOD = "grace_period"


class QueueToken(Base):
    __tablename__ = "queue_tokens"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4())
    )
    organization_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    service_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("services.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    counter_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("counters.id", ondelete="SET NULL"),
        nullable=True
    )
    
    token_code: Mapped[str] = mapped_column(String(20), nullable=False, index=True)  # e.g. "A-025"
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)            # e.g. 25
    pass_ref_code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True) # "CQ-9842-8821-2025"
    
    status: Mapped[TokenStatus] = mapped_column(
        Enum(TokenStatus, values_callable=lambda x: [e.value for e in x]),
        default=TokenStatus.WAITING,
        nullable=False,
        index=True
    )
    est_wait_minutes: Mapped[int] = mapped_column(Integer, default=8)
    
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc)
    )
    called_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
    serving_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
    grace_expiry: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships
    organization = relationship("Organization", back_populates="queue_tokens")
    service = relationship("Service", back_populates="queue_tokens")
    user = relationship("User", back_populates="queue_tokens")
    counter = relationship("Counter", back_populates="queue_tokens")
