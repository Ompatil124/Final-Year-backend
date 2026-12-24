from typing import List, Optional
from pydantic import BaseModel


class ServiceResponse(BaseModel):
    id: str
    name: str
    category: str
    type: str
    location: str
    wait: str
    waiting: int
    tone: str
    isOpen: bool
    iconName: str

    class Config:
        from_attributes = True


class DepartmentResponse(BaseModel):
    id: str
    name: str
    floor: str
    hall: str

    class Config:
        from_attributes = True


class OrganizationOverviewResponse(BaseModel):
    id: str
    name: str
    type: str
    address: str
    city: str
    state: str
    totalVisitorsToday: int
    activeCounters: str
    crowdLevel: str
    avgWait: str
    isOpen: bool
    departments: List[DepartmentResponse] = []


class CounterResponse(BaseModel):
    id: str
    counterNumber: str
    serviceName: Optional[str] = None
    isActive: bool
    currentServingToken: Optional[str] = None
