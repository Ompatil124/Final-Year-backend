import asyncio
import logging
import secrets
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select

from app.core.config import settings
from app.core.database import Base, engine, async_session_maker, keep_pool_warm
from app.core.security import get_password_hash
from app.models import (
    User, UserRole,
    Organization, Department, OrgType,
    Service, Counter,
    KnowledgeBaseItem
)
from app.routers import (
    auth_router,
    services_router,
    queue_router,
    history_router,
    notifications_router,
    support_router,
    admin_router,
    ai_copilot_router,
)
from app.services.grace import token_expiry_loop
from app.ws import ws_router

logger = logging.getLogger("civicqueue")


async def seed_initial_database():
    """Seeds initial demonstration data matching the frontend mock data."""
    async with async_session_maker() as session:
        # Check if users already exist
        user_check = await session.execute(select(User))
        if user_check.scalars().first():
            return

        # 1. Create Default Users with random one-time passwords, so no password
        # is ever written in the code. The demo student needs SEED_DEMO_DATA.
        admin_password = secrets.token_urlsafe(12)
        student_password = secrets.token_urlsafe(12)
        note = "Created %s with one-time password: %s (save it now; it is not shown again)"
        logger.warning(note, "admin@college.in", admin_password)
        if settings.SEED_DEMO_DATA:
            logger.warning(note, "student@college.in", student_password)
        student_user = User(
            id="user-student-001",
            name="Arjun Kumar",
            email="student@college.in",
            password_hash=get_password_hash(student_password),
            role=UserRole.STUDENT,
            phone="+91 9876543210",
            location="Pune, Maharashtra",
            notification_pref=True,
            email_updates_pref=True
        )
        admin_user = User(
            id="user-admin-001",
            name="Admin User",
            email="admin@college.in",
            password_hash=get_password_hash(admin_password),
            role=UserRole.ADMINISTRATOR,
            phone="+91 9123456789",
            location="Civic College",
            notification_pref=True,
            email_updates_pref=False
        )
        session.add_all([student_user, admin_user] if settings.SEED_DEMO_DATA else [admin_user])
        await session.flush()

        # 2. Create Civic College Organization
        college_org = Organization(
            id="org-civic-college",
            name="Civic College",
            type=OrgType.COLLEGE,
            address="Ground Floor, Main Administrative Hall, Civic College",
            city="Pune",
            state="Maharashtra",
            total_counters=12,
            active_counters=11,
            crowd_status="Moderate",
            is_open=True,
            total_visitors_today=1248
        )
        session.add(college_org)
        await session.flush()

        # 3. Create Departments with distinct building floors & halls
        admissions_dept = Department(
            id="dept-admissions",
            organization_id=college_org.id,
            name="Admissions Department",
            building_floor="Ground Floor",
            hall_name="Main Administrative Hall"
        )
        accounts_dept = Department(
            id="dept-accounts",
            organization_id=college_org.id,
            name="Accounts Section",
            building_floor="Ground Floor",
            hall_name="East Wing"
        )
        student_dept = Department(
            id="dept-student-section",
            organization_id=college_org.id,
            name="Student Affairs & Registration",
            building_floor="1st Floor",
            hall_name="Student Services Complex"
        )
        exam_dept = Department(
            id="dept-examination",
            organization_id=college_org.id,
            name="Examination & Certification",
            building_floor="2nd Floor",
            hall_name="Examination Wing"
        )
        session.add_all([admissions_dept, accounts_dept, student_dept, exam_dept])
        await session.flush()

        # 4. Create Services
        srv1 = Service(
            id="srv-doc-verify",
            organization_id=college_org.id,
            department_id=admissions_dept.id,
            name="Document Verification",
            category="Admissions",
            token_prefix="A",
            avg_service_time_mins=3,
            tone="amber",
            icon_name="FileCheck2"
        )
        srv2 = Service(
            id="srv-fee-pay",
            organization_id=college_org.id,
            department_id=accounts_dept.id,
            name="Fee Payment",
            category="Accounts",
            token_prefix="B",
            avg_service_time_mins=4,
            tone="orange",
            icon_name="Ticket"
        )
        srv3 = Service(
            id="srv-registration",
            organization_id=college_org.id,
            department_id=student_dept.id,
            name="Registration",
            category="Student Section",
            token_prefix="C",
            avg_service_time_mins=2,
            tone="green",
            icon_name="Building2"
        )
        srv4 = Service(
            id="srv-certificate",
            organization_id=college_org.id,
            department_id=exam_dept.id,
            name="Certificate Request",
            category="Examination",
            token_prefix="D",
            avg_service_time_mins=3,
            tone="brown",
            icon_name="ShieldCheck"
        )
        session.add_all([srv1, srv2, srv3, srv4])
        await session.flush()

        # 5. Create Counter 04
        counter_04 = Counter(
            id="counter-04",
            organization_id=college_org.id,
            department_id=admissions_dept.id,
            service_id=srv1.id,
            counter_number="04",
            operator_id=admin_user.id,
            is_active=True
        )
        session.add(counter_04)

        # 6. Seed RAG Knowledge Base items
        kb1 = KnowledgeBaseItem(
            category="Status",
            keywords="status, my token, token, queue, wait, ahead",
            question="What is my active queue status?",
            answer="Open **My Queue** to see your token, how many people are ahead, the estimated wait and your counter. If you have no token yet, join a queue from **Find Services**.",
            action_label="Track Live Queue",
            action_page="My Queue"
        )
        kb2 = KnowledgeBaseItem(
            category="Requirements",
            keywords="document, verification, require, paper, bring, need, id",
            question="What documents do I need for verification?",
            answer="For **Document Verification** at Admissions, please carry the following originals & 1 set of photocopies:\n\n1. 🪪 Government ID Proof (Aadhaar / Passport / Voter ID)\n2. 📜 10th & 12th Grade Marksheets\n3. 🎓 Transfer Certificate (TC) & Migration Certificate\n4. 🎟️ CivicQueue Digital Pass",
            action_label="View Digital Pass",
            action_page="Digital Pass"
        )
        kb3 = KnowledgeBaseItem(
            category="Location",
            keywords="counter, where, location, 04, map, hall",
            question="Where is Counter 04 located?",
            answer="Counter 04 is located on the **Ground Floor, Main Administrative Hall** of Civic College. Follow the brown signage past the main atrium.",
            action_label="View Queue Pass",
            action_page="Digital Pass"
        )
        session.add_all([kb1, kb2, kb3])

        await session.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize SQLite / PostgreSQL tables
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    # Seed default mock data
    await seed_initial_database()
    grace_task = asyncio.create_task(token_expiry_loop())
    warm_task = asyncio.create_task(keep_pool_warm())
    yield
    warm_task.cancel()
    grace_task.cancel()
    await engine.dispose()


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="FastAPI Backend for CivicQueue Smart Queue Management & Public Service Pass System",
    lifespan=lifespan
)

# Configure CORS Middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount REST API Routers
app.include_router(auth_router, prefix=settings.API_V1_STR)
app.include_router(services_router, prefix=settings.API_V1_STR)
app.include_router(queue_router, prefix=settings.API_V1_STR)
app.include_router(history_router, prefix=settings.API_V1_STR)
app.include_router(notifications_router, prefix=settings.API_V1_STR)
app.include_router(support_router, prefix=settings.API_V1_STR)
app.include_router(admin_router, prefix=settings.API_V1_STR)
app.include_router(ai_copilot_router, prefix=settings.API_V1_STR)

# Mount WebSocket Router
app.include_router(ws_router)


@app.get("/", tags=["Health"])
async def root_health_check():
    return {
        "status": "healthy",
        "app": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "docs": "/docs"
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
