"""Sign in with a provisioned account and revoke sessions on logout."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.auth import (COOKIE, CSRF_HEADER, Session, authenticate, current_session, demo_request,
                      issue_session, limit_login, origin_check, revoke_session)
from app.config import settings
from app.models.api import StatusResponse
from app.models.auth import LoginRequest, LoginResponse, User

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


@router.get("/config")
def login_config(request: Request) -> dict[str, bool]:
    return {"demo_mode": demo_request(request)}


@router.post("/login", response_model=LoginResponse)
def login(req: LoginRequest, request: Request, response: Response):
    origin_check(request)
    limit_login(request)
    user = authenticate(request, req)
    if user is None:
        raise HTTPException(401, "Invalid credentials.")
    token, csrf = issue_session(user, request.cookies.get(COOKIE))
    response.set_cookie(COOKIE, token, httponly=True, samesite="strict",
                        secure=settings.secure_cookies, max_age=settings.SESSION_TTL_SECONDS)
    response.headers[CSRF_HEADER] = csrf
    response.headers["Cache-Control"] = "no-store"
    return user


@router.post("/logout", response_model=StatusResponse, dependencies=[Depends(current_session)])
def logout(request: Request, response: Response):
    revoke_session(request)
    response.delete_cookie(COOKIE, httponly=True, samesite="strict", secure=settings.secure_cookies)
    return {"status": "logged_out"}


@router.get("/me", response_model=User)
def get_me(response: Response, session: Session = Depends(current_session)):
    response.headers[CSRF_HEADER] = session.csrf
    response.headers["Cache-Control"] = "no-store"
    return session.identity
