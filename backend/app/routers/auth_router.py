"""Authentication endpoints supporting session cookies and Bearer tokens."""

from fastapi import APIRouter, HTTPException, Response, status, Depends
from app.config import settings
from app.models.api import StatusResponse
from app.models.auth import LoginRequest, LoginResponse, User
from app.auth import authenticate_demo_user, create_session_token, get_current_user

router = APIRouter(prefix="/api/auth", tags=["Authentication"])

@router.post("/login", response_model=LoginResponse)
async def login(req: LoginRequest, response: Response):
    """Authenticate user with demo credentials and set HttpOnly signed session cookie."""
    if not settings.DEMO_MODE:
        raise HTTPException(status_code=401, detail="Demo authentication is disabled.")
    user = authenticate_demo_user(req.role, req.password)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials.")

    token = create_session_token(user)
    
    # Set HttpOnly SameSite=Lax signed cookie
    response.set_cookie(
        key="session_token",
        value=token,
        httponly=True,
        samesite="lax",
        secure=False, # Allows local development without HTTPS
        max_age=86400 * 7
    )
    
    return LoginResponse(
        user_id=user.user_id,
        display_name=user.display_name,
        role=user.role,
        token=token
    )

@router.post("/logout", response_model=StatusResponse, response_model_exclude_unset=True)
async def logout(response: Response):
    """Log out active session and clear cookie."""
    response.delete_cookie(key="session_token")
    return {"status": "logged_out", "message": "Session terminated successfully."}

@router.get("/me", response_model=User)
async def get_me(current_user: User = Depends(get_current_user)):
    """Retrieve currently authenticated session user."""
    return current_user
