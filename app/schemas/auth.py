import re
from typing import Optional
from pydantic import BaseModel, EmailStr, Field, field_validator


class UserPreferences(BaseModel):
    notifications: bool = True
    emailUpdates: bool = True


class UserRegister(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    phone: str = Field(max_length=20)
    location: str = Field(max_length=120)

    @field_validator("phone")
    @classmethod
    def valid_indian_mobile(cls, v: str) -> str:
        """Accepts 9876501234, 09876501234 or +91 98765 01234; stores +91 9876501234."""
        match = re.fullmatch(r"(?:\+?91|0)?([6-9][0-9]{9})", re.sub(r"[\s-]", "", v))
        if not match:
            raise ValueError("Enter a valid 10-digit mobile number")
        return f"+91 {match[1]}"

    @field_validator("location")
    @classmethod
    def location_not_blank(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2:
            raise ValueError("Enter your city or location")
        return v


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
