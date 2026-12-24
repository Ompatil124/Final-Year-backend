from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.rate_limit import check_register_limit, client_ip, login_limiter
from app.core.security import create_access_token, get_password_hash, verify_password
from app.models.user import User, UserRole
from app.schemas.auth import TokenResponse, UserLogin, UserPreferences, UserRegister, UserResponse, UserUpdate

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register_user(payload: UserRegister, request: Request, db: AsyncSession = Depends(get_db)):
    """Registers a new user account."""
    check_register_limit(request)
    existing = await db.execute(select(User).where(User.email == payload.email))
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An account with this email address already exists"
        )

    user = User(
        name=payload.name,
        email=payload.email,
        password_hash=get_password_hash(payload.password),
        role=UserRole.STUDENT,
        phone=payload.phone or "+91 9876543210",
        location=payload.location or "Pune, Maharashtra",
        notification_pref=True,
        email_updates_pref=True
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    token = create_access_token(subject=user.id, role=user.role.value)
    return TokenResponse(
        token=token,
        user=UserResponse(
            id=user.id,
            name=user.name,
            email=user.email,
            role=user.role.value,
            phone=user.phone,
            location=user.location,
            preferences=UserPreferences(
                notifications=user.notification_pref,
                emailUpdates=user.email_updates_pref
            )
        )
    )


@router.post("/login", response_model=TokenResponse)
async def login_user(payload: UserLogin, request: Request, db: AsyncSession = Depends(get_db)):
    """Authenticates user credentials and returns JWT token."""
    limit_key = f"{client_ip(request)}|{payload.email.lower()}"
    login_limiter.check(limit_key)
    result = await db.execute(select(User).where(User.email == payload.email))
    user = result.scalar_one_or_none()

    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password"
        )

    login_limiter.reset(limit_key)
    token = create_access_token(subject=user.id, role=user.role.value)
    return TokenResponse(
        token=token,
        user=UserResponse(
            id=user.id,
            name=user.name,
            email=user.email,
            role=user.role.value,
            phone=user.phone,
            location=user.location,
            preferences=UserPreferences(
                notifications=user.notification_pref,
                emailUpdates=user.email_updates_pref
            )
        )
    )


@router.get("/me", response_model=UserResponse)
async def get_my_profile(current_user: User = Depends(get_current_user)):
    """Returns profile details for the authenticated user."""
    return UserResponse(
        id=current_user.id,
        name=current_user.name,
        email=current_user.email,
        role=current_user.role.value,
        phone=current_user.phone,
        location=current_user.location,
        preferences=UserPreferences(
            notifications=current_user.notification_pref,
            emailUpdates=current_user.email_updates_pref
        )
    )


@router.patch("/me", response_model=UserResponse)
async def update_my_profile(
    payload: UserUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Updates user profile information."""
    if payload.name is not None:
        current_user.name = payload.name
    if payload.phone is not None:
        current_user.phone = payload.phone
    if payload.location is not None:
        current_user.location = payload.location
    if payload.notifications_pref is not None:
        current_user.notification_pref = payload.notifications_pref
    if payload.email_updates_pref is not None:
        current_user.email_updates_pref = payload.email_updates_pref

    await db.commit()
    await db.refresh(current_user)

    return UserResponse(
        id=current_user.id,
        name=current_user.name,
        email=current_user.email,
        role=current_user.role.value,
        phone=current_user.phone,
        location=current_user.location,
        preferences=UserPreferences(
            notifications=current_user.notification_pref,
            emailUpdates=current_user.email_updates_pref
        )
    )
