import enum
import uuid
from datetime import datetime, timezone
from sqlalchemy import DateTime, Enum, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class ChatMode(str, enum.Enum):
    AGENT = "agent"
    AI = "ai"


class ChatSender(str, enum.Enum):
    USER = "user"
    AGENT = "agent"
    AI = "ai"


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    session_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    mode: Mapped[ChatMode] = mapped_column(
        Enum(ChatMode, values_callable=lambda x: [e.value for e in x]),
        default=ChatMode.AGENT,
        nullable=False
    )
    sender: Mapped[ChatSender] = mapped_column(
        Enum(ChatSender, values_callable=lambda x: [e.value for e in x]),
        default=ChatSender.USER,
        nullable=False
    )
    message: Mapped[str] = mapped_column(Text, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc)
    )

    # Relationships
    user = relationship("User", back_populates="chat_messages")
