import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.dependencies import _user_out, get_current_account, require_admin
from app.models import User
from app.schemas.auth import (
    OTPRequest,
    OTPRequestSent,
    OTPVerified,
    OTPVerify,
    StaffLogin,
    StaffLoginResponse,
    StaffUnlock,
    UserOut,
)
from app.services import auth_service, rate_limit, student_store
from app.services.client_ip import client_ip
from app.services.privacy import mask_email, mask_identifier
from app.services.whatsapp_service import send_message

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

OTP_TTL_MINUTES = student_store.OTP_TTL_SECONDS // 60

OTP_REQUEST_GENERIC_DETAIL = "Too many verification requests. Please try again later."
OTP_VERIFY_GENERIC_DETAIL = "Too many verification attempts. Please try again later."
STAFF_LOGIN_GENERIC_DETAIL = "Too many login attempts. Please try again later."

OTP_REQUEST_PHONE_MINUTE_LIMIT = 3
OTP_REQUEST_PHONE_HOUR_LIMIT = 10
OTP_REQUEST_IP_LIMIT = 10
OTP_REQUEST_IP_WINDOW_SECONDS = 10 * 60

OTP_VERIFY_IP_LIMIT = 20
OTP_VERIFY_PHONE_LIMIT = 10
OTP_VERIFY_WINDOW_SECONDS = 15 * 60

STAFF_LOGIN_EMAIL_LIMIT = 5
STAFF_LOGIN_IP_LIMIT = 10
STAFF_LOGIN_WINDOW_SECONDS = 15 * 60


def _normalize_phone(phone_number: str) -> str:
    return str(phone_number or "").strip()


def _deliver_otp(phone_number: str) -> None:
    """Create and send an OTP for a registered number (background task)."""
    try:
        result = student_store.request_otp(phone_number)
    except student_store.OTPRequestRateLimited:
        return
    except Exception:  # noqa: BLE001 - background delivery must not crash the API
        logger.warning(
            "Could not create verification code for %s", mask_identifier(phone_number)
        )
        return

    student, code = result["student"], result["code"]
    message = (
        f"Your LimkoBot verification code is {code}. "
        f"It expires in {OTP_TTL_MINUTES} minutes."
    )
    try:
        send_message(student["phone_number"], message)
    except Exception:  # noqa: BLE001 - a send failure must not leak or crash
        logger.warning(
            "Could not send verification code to %s", mask_identifier(phone_number)
        )


@router.post("/otp/request", response_model=OTPRequestSent)
def request_otp(
    payload: OTPRequest,
    request: Request,
    background_tasks: BackgroundTasks,
) -> OTPRequestSent:
    phone = _normalize_phone(payload.phone_number)
    ip = client_ip(request)

    if not (
        rate_limit.allow_action(
            "otp_request_phone", phone, OTP_REQUEST_PHONE_MINUTE_LIMIT, 60
        )
        and rate_limit.allow_action("otp_request_phone", phone, OTP_REQUEST_PHONE_HOUR_LIMIT, 3600)
        and rate_limit.allow_action("otp_request_ip", ip, OTP_REQUEST_IP_LIMIT, OTP_REQUEST_IP_WINDOW_SECONDS)
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=OTP_REQUEST_GENERIC_DETAIL,
        )

    # Unknown numbers get the same response, but nothing is created or sent.
    if student_store.is_registered_phone(phone):
        background_tasks.add_task(_deliver_otp, phone)

    return OTPRequestSent(status="sent", expires_in_minutes=OTP_TTL_MINUTES)


@router.post("/otp/verify", response_model=OTPVerified)
def verify_otp(payload: OTPVerify, request: Request) -> OTPVerified:
    phone = _normalize_phone(payload.phone_number)
    ip = client_ip(request)

    if not (
        rate_limit.allow_action(
            "otp_verify_ip", ip, OTP_VERIFY_IP_LIMIT, OTP_VERIFY_WINDOW_SECONDS
        )
        and rate_limit.allow_action(
            "otp_verify_phone", phone, OTP_VERIFY_PHONE_LIMIT, OTP_VERIFY_WINDOW_SECONDS
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=OTP_VERIFY_GENERIC_DETAIL,
        )

    student = student_store.verify_otp(phone, payload.code)
    if student is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired verification code",
        )

    rate_limit.clear_action("otp_verify_phone", phone)

    token = auth_service.create_student_access_token(student["student_id"])
    return OTPVerified(
        status="verified",
        token=token,
        expires_in=auth_service.STUDENT_TOKEN_EXPIRE_MINUTES * 60,
    )


@router.post("/staff/login", response_model=StaffLoginResponse)
def staff_login(
    payload: StaffLogin,
    request: Request,
    db: Session = Depends(get_db),
) -> StaffLoginResponse:
    """Email + password login for dashboard staff (admin routes check the role)."""
    email = payload.email.strip().lower()
    ip = client_ip(request)

    if not (
        rate_limit.allow_action(
            "staff_login_email", email, STAFF_LOGIN_EMAIL_LIMIT, STAFF_LOGIN_WINDOW_SECONDS
        )
        and rate_limit.allow_action(
            "staff_login_ip", ip, STAFF_LOGIN_IP_LIMIT, STAFF_LOGIN_WINDOW_SECONDS
        )
    ):
        logger.warning(
            "Staff login throttled for %s", mask_email(email)
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=STAFF_LOGIN_GENERIC_DETAIL,
        )

    user = db.query(User).filter(func.lower(User.email) == email).first()
    if user is None or not auth_service.verify_password(
        payload.password, user.hashed_password
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    rate_limit.clear_action("staff_login_email", email)
    rate_limit.clear_action("staff_login_ip", ip)
    token = auth_service.create_access_token(str(user.id), user.phone, user.role)
    return StaffLoginResponse(
        token=token,
        expires_in=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user=_user_out(user),
    )


@router.post("/staff/unlock")
def staff_unlock(
    payload: StaffUnlock,
    _admin: User = Depends(require_admin),
) -> dict:
    """Admin-only: clear staff login throttling so a locked account can retry."""
    email = payload.email.strip().lower()
    rate_limit.clear_action("staff_login_email", email)
    if payload.ip:
        rate_limit.clear_action("staff_login_ip", payload.ip.strip())
    return {"status": "unlocked"}


@router.get("/me", response_model=UserOut)
def get_me(account: UserOut = Depends(get_current_account)) -> UserOut:
    return account
