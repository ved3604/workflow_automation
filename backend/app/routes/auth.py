import hmac
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.config import settings
from app.security import create_admin_token, verify_api_key

router = APIRouter(prefix="/auth", tags=["Authentication"])


class LoginRequest(BaseModel):
    email: str = Field(..., json_schema_extra={"example": "admin@resilientauto.io"})
    password: str = Field(..., json_schema_extra={"example": "********"})


@router.post("/login")
def login(payload: LoginRequest):
    email_ok = hmac.compare_digest(payload.email.strip().lower(), settings.ADMIN_EMAIL.strip().lower())
    pass_ok = hmac.compare_digest(payload.password, settings.ADMIN_PASSWORD)
    if not (email_ok and pass_ok):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    token = create_admin_token(settings.ADMIN_EMAIL)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {"email": settings.ADMIN_EMAIL, "role": "super_admin"},
    }


@router.get("/me")
def me(principal: str = Depends(verify_api_key)):
    return {"email": principal, "role": "super_admin"}
