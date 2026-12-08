"""Provisioned accounts, opaque revocable sessions, and request authentication."""

from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256, scrypt
from hmac import compare_digest
from pathlib import Path
from secrets import token_bytes, token_urlsafe
from threading import Lock
from time import monotonic

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, TypeAdapter

from app.config import configured_key, settings
from app.models.auth import User

DEMO_USERS = {
    "controller": ("sarah_controller", "Sarah Jenkins (Controller)"),
    "specialist": ("alex_specialist", "Alex Rivera (Migration Specialist)"),
    "admin": ("jordan_admin", "Jordan Lee (Lead Admin)"),
    "viewer": ("dave_principal", "Dave Vance (Dealer Principal / Viewer)"),
}
COOKIE = "session_token"
CSRF_HEADER = "X-CSRF-Token"
LOOPBACK = {"localhost", "127.0.0.1", "::1"}
_lock = Lock()
_attempts = OrderedDict()
_sessions = {}
_dummy_hash = "0" * 32 + ":" + "0" * 128
# Hashes of retired public demo passwords.
RETIRED = frozenset(('9bde7e840afd41d00044c63dadd4eca56addd70f880f60d4145ac7e67b9e412e', '7ed76be808b72e0c6a6852d7e9dc304c609a9ebfd01bf84591fba0ab55b6cad2', '240be518fabd2724ddb6f04eeb1da5967448d7e831c08c8fa822809f74c720a9', '65375049b9e4d7cad6c9ba286fdeb9394b28135a3e84136404cfccfdcc438894'))


class Account(User):
    password_hash: str


@dataclass(frozen=True)
class Session:
    identity: User
    csrf: str
    expires: float
    demo: bool


def password_hash(password, salt):
    return scrypt(password.encode(), salt=salt, n=16384, r=8, p=1).hex()


def strong_password(password):
    return len(password) >= 16 and sha256(password.encode()).hexdigest() not in RETIRED


def encode_password(password):
    if not strong_password(password):
        raise ValueError("Use a unique password of at least 16 characters.")
    salt = token_bytes(16)
    return f"{salt.hex()}:{password_hash(password, salt)}"


@lru_cache(maxsize=16)
def demo_account(role, password):
    if not role or not strong_password(password):
        return None
    username, display_name = DEMO_USERS[role]
    return Account(user_id=f"usr_{role}_01", username=username, display_name=display_name,
                   role=role, password_hash=encode_password(password))


@lru_cache(maxsize=8)
def provisioned_accounts(path, modified_at, size):
    accounts = TypeAdapter(list[Account]).validate_json(Path(path).read_bytes())
    by_name = {account.username.casefold(): account for account in accounts}
    if len(by_name) != len(accounts) or len({account.user_id for account in accounts}) != len(accounts):
        raise ValueError("Each configured username and account ID must be unique.")
    return by_name


def demo_enabled():
    return settings.DEMO_MODE and not settings.secure_cookies


def demo_request(request):
    if not demo_enabled() or request.url.hostname not in LOOPBACK or request.client is None:
        return False
    peer = request.client.host
    return peer in LOOPBACK or bool(settings.DEMO_DOCKER_GATEWAY and peer == settings.DEMO_DOCKER_GATEWAY)


def authenticate(request, login):
    if demo_request(request):
        account = demo_account(login.role, getattr(settings, f"DEMO_{login.role.upper()}_PASSWORD", ""))
    elif settings.DEMO_MODE:
        raise HTTPException(403, "Demo authentication is restricted to local development.")
    else:
        if not settings.AUTH_USERS_FILE:
            raise HTTPException(503, "Configure AUTH_USERS_FILE to enable account login.")
        try:
            path = Path(settings.AUTH_USERS_FILE)
            stat = path.stat()
            if stat.st_mode & 0o077 or stat.st_size > 1024 * 1024:
                raise ValueError("Invalid account file permissions or size.")
            account = provisioned_accounts(str(path), stat.st_mtime_ns, stat.st_size).get(
                (login.username or "").casefold()
            )
        except (OSError, ValueError):
            raise HTTPException(503, "The private account file could not be loaded.") from None
    stored = account.password_hash if account else _dummy_hash
    try:
        salt, digest = stored.split(":")
        match = compare_digest(password_hash(login.password, bytes.fromhex(salt)), digest)
    except ValueError:
        match = False
    if not (account and match and strong_password(login.password)):
        return None
    return User.model_validate(account.model_dump())


def limit_login(request):
    source = request.client.host if request.client else "unknown"
    now = monotonic()
    with _lock:
        while _attempts and next(iter(_attempts.values()))[0] <= now:
            _attempts.popitem(last=False)
        if source not in _attempts and len(_attempts) >= 4096:
            raise HTTPException(429, "Try again later.", headers={"Retry-After": "60"})
        end, count = _attempts.get(source, (now + 60, 0))
        if count >= settings.LOGIN_ATTEMPTS_PER_MINUTE:
            raise HTTPException(429, "Too many sign-in attempts.", headers={"Retry-After": str(max(1, int(end-now)))})
        _attempts[source] = (end, count + 1)


def origin_check(request):
    origin = request.headers.get("origin")
    if origin and origin not in {*settings.frontend_origins, str(request.base_url).rstrip("/")}:
        raise HTTPException(403, "Unexpected request origin.")


def session_key():
    try:
        return configured_key("SESSION_SECRET_KEY")
    except ValueError as error:
        raise HTTPException(503, str(error)) from error


def token_digest(token, key):
    return sha256(f"{key}:{token}".encode()).digest()


def issue_session(user, previous=None):
    key = session_key()
    token, csrf = token_urlsafe(32), token_urlsafe(32)
    with _lock:
        now = monotonic()
        for digest in [digest for digest, session in _sessions.items() if session.expires <= now]:
            del _sessions[digest]
        if previous:
            _sessions.pop(token_digest(previous, key), None)
        if len(_sessions) >= 2048:
            raise HTTPException(503, "Session capacity reached. Try again later.")
        _sessions[token_digest(token, key)] = Session(user, csrf, now + settings.SESSION_TTL_SECONDS, settings.DEMO_MODE)
    return token, csrf


def revoke_session(request):
    token = request.cookies.get(COOKIE)
    if token:
        with _lock:
            _sessions.pop(token_digest(token, session_key()), None)


def current_session(request: Request):
    token = request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(401, "Authentication required. Please log in.")
    digest = token_digest(token, session_key())
    with _lock:
        session = _sessions.get(digest)
        if session and session.expires <= monotonic():
            _sessions.pop(digest)
            session = None
    if not session or session.demo != settings.DEMO_MODE or (session.demo and not demo_request(request)):
        raise HTTPException(401, "Invalid or expired session. Please log in.")
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        check_csrf(request, session)
    return session


def check_csrf(request, session):
    origin_check(request)
    if not compare_digest(session.csrf.encode(), request.headers.get(CSRF_HEADER, "").encode()):
        raise HTTPException(403, "Missing or invalid CSRF token.")


def get_current_user(session: Session = Depends(current_session)):
    return session.identity


def require_role(allowed_roles):
    async def role_checker(user: User = Depends(get_current_user)):
        if user.role not in allowed_roles:
            raise HTTPException(403, "This role is not authorized for this operation.")
        return user
    return role_checker


DATA_ROLES = ["specialist", "controller", "admin"]
RELEASE_ROLES = ["controller", "admin"]
