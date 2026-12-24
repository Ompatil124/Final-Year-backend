import enum
import uuid
from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class OrgType(str, enum.Enum):
    COLLEGE = "College"
    HOSPITAL = "Hospital"
    GOVERNMENT = "Government"
    BANK = "Bank"
    UNIVERSITY = "University"


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4())
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    type: Mapped[OrgType] = mapped_column(
        Enum(OrgType, values_callable=lambda x: [e.value for e in x]),
        default=OrgType.COLLEGE,
        nullable=False
    )
    address: Mapped[str] = mapped_column(Text, nullable=False)
    city: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    state: Mapped[str] = mapped_column(String(100), nullable=False)
    total_counters: Mapped[int] = mapped_column(Integer, default=12)
    active_counters: Mapped[int] = mapped_column(Integer, default=11)
    crowd_status: Mapped[str] = mapped_column(String(50), default="Moderate")  # Low, Moderate, High
    is_open: Mapped[bool] = mapped_column(Boolean, default=True)
    operating_hours: Mapped[str] = mapped_column(String(100), default="Mon-Sat 8:30 AM - 5:00 PM")
    total_visitors_today: Mapped[int] = mapped_column(Integer, default=1248)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc)
    )

    # Relationships
    departments = relationship("Department", back_populates="organization", cascade="all, delete-orphan")
    services = relationship("Service", back_populates="organization", cascade="all, delete-orphan")
    counters = relationship("Counter", back_populates="organization", cascade="all, delete-orphan")
    queue_tokens = relationship("QueueToken", back_populates="organization", cascade="all, delete-orphan")


class Department(Base):
    __tablename__ = "departments"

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
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    building_floor: Mapped[str] = mapped_column(String(100), default="Ground Floor")
    hall_name: Mapped[str] = mapped_column(String(100), default="Main Administrative Hall")

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc)
    )

    # Relationships
    organization = relationship("Organization", back_populates="departments")
    services = relationship("Service", back_populates="department", cascade="all, delete-orphan")
    counters = relationship("Counter", back_populates="department", cascade="all, delete-orphan")
