"""Authentication endpoints supporting session cookies and Bearer tokens."""

from fastapi import APIRouter, HTTPException, Response, status, Depends
from app.config import settings
from app.models.auth import LoginRequest, LoginResponse, User
from app.auth import DEMO_USERS, create_session_token, get_current_user

router = APIRouter(prefix="/api/auth", tags=["Authentication"])

@router.post("/login", response_model=LoginResponse)
async def login(req: LoginRequest, response: Response):
    """Authenticate user with demo credentials and set HttpOnly signed session cookie."""
    user_data = DEMO_USERS.get(req.role)
    if not user_data or user_data["password"] != req.password:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials. For demo: role 'controller' with password 'controller123', 'specialist' with 'specialist123'."
        )
    
    user = User(
        user_id=user_data["user_id"],
        username=user_data["username"],
        display_name=user_data["display_name"],
        role=user_data["role"]
    )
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

@router.post("/logout")
async def logout(response: Response):
    """Log out active session and clear cookie."""
    response.delete_cookie(key="session_token")
    return {"status": "logged_out", "message": "Session terminated successfully."}

@router.get("/me", response_model=User)
async def get_me(current_user: User = Depends(get_current_user)):
    """Retrieve currently authenticated session user."""
    return current_user
