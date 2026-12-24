from typing import Optional
from pydantic import BaseModel, EmailStr, Field


class UserPreferences(BaseModel):
    notifications: bool = True
    emailUpdates: bool = True


class UserRegister(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    phone: Optional[str] = Field(default="+91 9876543210", max_length=20)
    location: Optional[str] = Field(default="Pune, Maharashtra", max_length=120)


class UserLogin(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


class UserResponse(BaseModel):
    id: str
    name: str
    email: str
    role: str
    phone: Optional[str] = None
    location: Optional[str] = None
    preferences: Optional[UserPreferences] = None

    class Config:
        from_attributes = True


class TokenResponse(BaseModel):
    token: str
    user: UserResponse


class UserUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    phone: Optional[str] = Field(default=None, max_length=20)
    location: Optional[str] = Field(default=None, max_length=120)
    notifications_pref: Optional[bool] = None
    email_updates_pref: Optional[bool] = None
