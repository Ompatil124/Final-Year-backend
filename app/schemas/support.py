from typing import List, Optional
from pydantic import BaseModel, Field


class SupportTicketCreate(BaseModel):
    issueType: str = Field(max_length=100)
    details: str = Field(min_length=1, max_length=2000)


class SupportTicketResponse(BaseModel):
    ticketRef: str
    message: str


class ComplaintCreate(BaseModel):
    category: str = Field(max_length=100)
    details: str = Field(min_length=1, max_length=2000)


class ComplaintResponse(BaseModel):
    complaintRef: str
    message: str


class FAQResponse(BaseModel):
    id: str
    q: str
    a: str


class ChatMessageCreate(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    mode: Optional[str] = Field(default="agent", max_length=10)  # 'agent' or 'ai'
    sessionId: Optional[str] = Field(default="default", max_length=64)


class ChatMessageResponse(BaseModel):
    sender: str
    text: str
    time: str
