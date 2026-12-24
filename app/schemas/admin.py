from typing import List, Optional
from pydantic import BaseModel, Field


class MetricItem(BaseModel):
    label: str
    value: str
    change: str


class AdminMetricsResponse(BaseModel):
    totalVisitors: str
    totalVisitorsChange: str
    waitingNow: str
    waitingNowChange: str
    completedToday: str
    completedChange: str
    activeQueues: str
    activeQueuesChange: str
    averageWaitTime: str
    averageWaitChange: str
    activeCounters: str
    activeCountersUtil: str
    crowdLevel: Optional[str] = "Low"
    operatingStatus: Optional[str] = "Operating normally"
    queueVelocity: Optional[str] = "1 / 10 min"
    peakPeriod: Optional[str] = "11:00 AM – 1:00 PM"
    metrics: Optional[List[MetricItem]] = None


CommandCenterStatsResponse = AdminMetricsResponse


class WaitingTokenItem(BaseModel):
    id: str
    tokenCode: str
    sequenceNumber: int
    serviceId: str
    serviceName: str
    userName: str
    status: str
    joinedAt: str
    estWaitMinutes: int


class CallNextRequest(BaseModel):
    counterId: Optional[str] = None  # counter id or number; defaults to the caller's own counter
    serviceId: Optional[str] = None
    tokenId: Optional[str] = None


class CallNextResponse(BaseModel):
    message: str
    calledToken: Optional[str] = None
    tokenId: Optional[str] = None
    tokenCode: Optional[str] = None
    counterNumber: str
    serviceName: Optional[str] = None
    userName: Optional[str] = None


class CounterCreate(BaseModel):
    counterNumber: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9-]+$")
    serviceId: str = Field(max_length=36)


class CounterItem(BaseModel):
    id: str
    counterNumber: str
    serviceId: Optional[str] = None
    serviceName: Optional[str] = None
    operatorName: Optional[str] = None
    isMine: bool = False
    servingTokenId: Optional[str] = None
    servingTokenCode: Optional[str] = None
    servingUserName: Optional[str] = None
    servingServiceName: Optional[str] = None
