from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.core.database import get_db
from app.models.organization import Department, Organization, OrgType
from app.models.queue_token import QueueToken, TokenStatus
from app.models.service import Counter, Service
from app.schemas.service import DepartmentResponse, OrganizationOverviewResponse, ServiceResponse
from app.services.wait_time import calculate_wait_time_minutes

router = APIRouter(tags=["Services & Organizations"])


@router.get("/services", response_model=List[ServiceResponse])
async def list_services(
    city: Optional[str] = Query(None),
    category: Optional[str] = Query("All"),
    search: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db)
):
    """
    Lists services matching search queries, category filters, and locations.
    Calculates dynamic waiting counts and estimated wait times.
    """
    waiting = (
        select(func.count(QueueToken.id))
        .where(QueueToken.service_id == Service.id, QueueToken.status == TokenStatus.WAITING)
        .scalar_subquery()
    )
    open_counters = (
        select(func.count(Counter.id))
        .where(Counter.service_id == Service.id, Counter.is_active == True)
        .scalar_subquery()
    )
    query = (
        select(Service, waiting, open_counters)
        .join(Service.organization)
        .options(joinedload(Service.organization))
        .where(Service.is_active == True)
    )

    if category and category != "All":
        if category not in {t.value for t in OrgType}:
            return []  # unknown type: the database would reject it with an error
        query = query.where(Organization.type == category)

    if search:
        search_pattern = f"%{search.lower()}%"
        query = query.where(
            func.lower(Service.name).like(search_pattern) |
            func.lower(Service.category).like(search_pattern)
        )

    rows = (await db.execute(query)).all()

    response_list: List[ServiceResponse] = []

    for s, waiting_count, counter_count in rows:
        active_counters = counter_count or 1

        _, wait_str = calculate_wait_time_minutes(
            people_ahead=waiting_count,
            avg_service_time_mins=s.avg_service_time_mins,
            active_counters_count=active_counters
        )

        response_list.append(ServiceResponse(
            id=s.id,
            name=s.name,
            category=s.category,
            type=s.organization.type.value if hasattr(s.organization.type, 'value') else s.organization.type,
            location=f"{s.organization.city}, {s.organization.state}",
            wait=wait_str,
            waiting=waiting_count,
            tone=s.tone,
            isOpen=s.organization.is_open,
            iconName=s.icon_name
        ))

    return response_list


@router.get("/organizations/{org_id}/overview", response_model=OrganizationOverviewResponse)
async def get_organization_overview(org_id: str, db: AsyncSession = Depends(get_db)):
    """Returns organizational command overview, departments, and crowd metrics."""
    query = (
        select(Organization)
        .options(selectinload(Organization.departments))
        .where(Organization.id == org_id)
    )
    result = await db.execute(query)
    org = result.scalar_one_or_none()

    if not org:
        # Return default first org if specific ID not found
        first_query = select(Organization).options(selectinload(Organization.departments))
        org = (await db.execute(first_query)).scalars().first()
        if not org:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")

    dept_responses = [
        DepartmentResponse(
            id=d.id,
            name=d.name,
            floor=d.building_floor,
            hall=d.hall_name
        )
        for d in org.departments
    ]

    return OrganizationOverviewResponse(
        id=org.id,
        name=org.name,
        type=org.type.value if hasattr(org.type, 'value') else org.type,
        address=org.address,
        city=org.city,
        state=org.state,
        totalVisitorsToday=org.total_visitors_today,
        activeCounters=f"{org.active_counters} / {org.total_counters}",
        crowdLevel=org.crowd_status,
        avgWait="~12 min average wait",
        isOpen=org.is_open,
        departments=dept_responses
    )
