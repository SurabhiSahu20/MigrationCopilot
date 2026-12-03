import hmac
import hashlib
import json
import base64
import time
from functools import lru_cache
from secrets import token_bytes
from threading import Lock

import duckdb
from typing import Optional, List, Dict
from fastapi import Request, HTTPException, status, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from app.config import configured_key, settings
from app.models.auth import User, RoleType

DEMO_USERS: Dict[RoleType, Dict[str, str]] = {
    "controller": {
        "user_id": "usr_controller_01",
        "username": "sarah_controller",
        "display_name": "Sarah Jenkins (Controller)",
        "role": "controller",
    },
    "specialist": {
        "user_id": "usr_specialist_01",
        "username": "alex_specialist",
        "display_name": "Alex Rivera (Migration Specialist)",
        "role": "specialist",
    },
    "admin": {
        "user_id": "usr_admin_01",
        "username": "jordan_admin",
        "display_name": "Jordan Lee (Lead Admin)",
        "role": "admin",
        "password": "admin123",
    },
    "viewer": {
        "user_id": "usr_viewer_01",
        "username": "dave_principal",
        "display_name": "Dave Vance (Dealer Principal / Viewer)",
        "role": "viewer",
        "password": "viewer123",
    },
}

_users_lock = Lock()


def password_hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1).hex()


@lru_cache(maxsize=1)
def seeded_users(controller_password, specialist_password):
    conn = duckdb.connect(":memory:")
    conn.execute("""
        CREATE TABLE users (
            id VARCHAR PRIMARY KEY, username VARCHAR UNIQUE NOT NULL,
            display_name VARCHAR NOT NULL, role VARCHAR UNIQUE NOT NULL,
            password_hash VARCHAR NOT NULL
        )
    """)
    passwords = {"controller": controller_password, "specialist": specialist_password}
    for role, account in DEMO_USERS.items():
        password = passwords.get(role, account.get("password"))
        if not password:
            continue
        salt = token_bytes(16)
        hashed = password_hash(password, salt)
        conn.execute("INSERT INTO users VALUES (?, ?, ?, ?, ?)", [
            account["user_id"], account["username"], account["display_name"], role,
            f"{salt.hex()}:{hashed}",
        ])
    return conn


def authenticate_demo_user(role, password):
    if not settings.DEMO_MODE:
        return None
    with _users_lock:
        conn = seeded_users(settings.DEMO_CONTROLLER_PASSWORD, settings.DEMO_SPECIALIST_PASSWORD)
        account = conn.execute("""
            SELECT id, username, display_name, role, password_hash FROM users WHERE role = ?
        """, [role]).fetchone()
    if account is None:
        return None
    user_id, username, display_name, role, stored_hash = account
    salt, expected = stored_hash.split(":")
    if not hmac.compare_digest(password_hash(password, bytes.fromhex(salt)), expected):
        return None
    return User(user_id=user_id, username=username, display_name=display_name, role=role)


security = HTTPBearer(auto_error=False)

def session_key() -> bytes:
    try:
        return configured_key("SESSION_SECRET_KEY").encode()
    except ValueError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


def create_session_token(user: User) -> str:
    """Create a tamper-evident HMAC-SHA256 session token."""
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "user_id": user.user_id,
        "username": user.username,
        "display_name": user.display_name,
        "role": user.role,
        "iat": int(time.time()),
        "exp": int(time.time()) + 86400 * 7,
    }
    header_b64 = base64.urlsafe_b64encode(json.dumps(header).encode()).decode().rstrip("=")
    payload_b64 = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    signing_input = f"{header_b64}.{payload_b64}".encode()
    signature = hmac.new(session_key(), signing_input, hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(signature).decode().rstrip("=")
    return f"{header_b64}.{payload_b64}.{sig_b64}"

def verify_session_token(token: str) -> Optional[User]:
    """Verify HMAC-SHA256 signature and return User."""
    key = session_key()
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return None
        header_b64, payload_b64, sig_b64 = parts
        signing_input = f"{header_b64}.{payload_b64}".encode()
        expected_sig = hmac.new(key, signing_input, hashlib.sha256).digest()
        actual_sig = base64.urlsafe_b64decode(sig_b64 + "=" * (-len(sig_b64) % 4))
        if not hmac.compare_digest(expected_sig, actual_sig):
            return None
        
        payload_bytes = base64.urlsafe_b64decode(payload_b64 + "=" * (-len(payload_b64) % 4))
        payload = json.loads(payload_bytes.decode())
        if payload.get("exp", 0) < time.time():
            return None
        
        return User(
            user_id=payload["user_id"],
            username=payload["username"],
            display_name=payload["display_name"],
            role=payload["role"]
        )
    except Exception:
        return None

async def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security)
) -> User:
    """Extract authenticated user from cookie or Authorization header."""
    if not settings.DEMO_MODE:
        raise HTTPException(status_code=401, detail="Demo authentication is disabled.")
    token = request.cookies.get("session_token")
    if not token and credentials:
        token = credentials.credentials
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please log in."
        )
    user = verify_session_token(token)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session token."
        )
    return user

def require_role(allowed_roles: List[RoleType]):
    """FastAPI dependency factory enforcing strict RBAC role checks."""
    async def role_checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission denied: role '{user.role}' is not authorized. Requires one of {allowed_roles}."
            )
        return user
    return role_checker
