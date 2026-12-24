from typing import List, Optional
from datetime import datetime
from pydantic import BaseModel


class JoinQueueRequest(BaseModel):
    serviceId: str


class QueueTimelineItem(BaseModel):
    token: str
    label: str
    status: str  # 'completed' | 'serving' | 'next' | 'you' | 'waiting'


class ActiveTokenDetail(BaseModel):
    id: str
    tokenCode: str
    passRefCode: str
    serviceName: str
    category: str
    orgName: str
    counter: str
    counterLocation: str
    nowServing: str
    next: str
    peopleAhead: int
    estWait: str
    tokensServed: int
    totalTokens: int
    status: str
    joinedAt: datetime
    timeline: List[QueueTimelineItem] = []
    requiredDocs: List[str] = []


class ActiveQueueResponse(BaseModel):
    hasActiveToken: bool
    token: Optional[ActiveTokenDetail] = None
    activeTokens: List[ActiveTokenDetail] = []


class QueueHistoryItem(BaseModel):
    token: str
    organization: str
    service: str
    date: str
    waitTime: str
    serviceTime: str
    status: str


class QueueHistorySummary(BaseModel):
    totalVisits: int
    avgWaitTime: str
    timeSaved: str


class QueueHistoryResponse(BaseModel):
    summary: QueueHistorySummary
    records: List[QueueHistoryItem]


class ExtendGraceRequest(BaseModel):
    minutes: int = 5
