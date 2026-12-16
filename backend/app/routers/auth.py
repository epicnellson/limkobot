from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.dependencies import _user_out, get_current_account
from app.models import User
from app.schemas.auth import (
    OTPRequest,
    OTPRequestSent,
    OTPVerify,
    OTPVerified,
    StaffLogin,
    StaffLoginResponse,
    UserOut,
)
from app.services import auth_service, student_store
from app.services.whatsapp_service import send_message

router = APIRouter(prefix="/auth", tags=["auth"])

OTP_TTL_MINUTES = student_store.OTP_TTL_SECONDS // 60


@router.post("/otp/request", response_model=OTPRequestSent)
def request_otp(payload: OTPRequest) -> OTPRequestSent:
    try:
        result = student_store.request_otp(payload.phone_number)
    except student_store.OTPRequestRateLimited:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                "Too many verification requests for this number. "
                "Please wait a minute and try again."
            ),
        )
    student, code = result["student"], result["code"]

    message = (
        f"Your LimkoBot verification code is {code}. "
        f"It expires in {OTP_TTL_MINUTES} minutes."
    )
    send_message(student["phone_number"], message)

    return OTPRequestSent(status="sent", expires_in_minutes=OTP_TTL_MINUTES)


@router.post("/otp/verify", response_model=OTPVerified)
def verify_otp(payload: OTPVerify) -> OTPVerified:
    student = student_store.verify_otp(payload.phone_number, payload.code)
    if student is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired verification code",
        )

    token = auth_service.create_student_access_token(student["student_id"])
    return OTPVerified(
        status="verified",
        token=token,
        expires_in=auth_service.STUDENT_TOKEN_EXPIRE_MINUTES * 60,
    )


@router.post("/staff/login", response_model=StaffLoginResponse)
def staff_login(
    payload: StaffLogin, db: Session = Depends(get_db)
) -> StaffLoginResponse:
    """Email + password login for dashboard staff (admin routes check the role)."""
    email = payload.email.strip().lower()
    user = db.query(User).filter(func.lower(User.email) == email).first()
    if user is None or not auth_service.verify_password(
        payload.password, user.hashed_password
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    token = auth_service.create_access_token(str(user.id), user.phone, user.role)
    return StaffLoginResponse(
        token=token,
        expires_in=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=_user_out(user),
    )


@router.get("/me", response_model=UserOut)
def get_me(account: UserOut = Depends(get_current_account)) -> UserOut:
    return account
