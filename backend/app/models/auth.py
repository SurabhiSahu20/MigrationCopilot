from pydantic import BaseModel, Field
from typing import Literal

RoleType = Literal["admin", "controller", "specialist", "viewer"]

class User(BaseModel):
    user_id: str
    username: str
    display_name: str
    role: RoleType

class LoginRequest(BaseModel):
    role: RoleType | None = None
    username: str | None = Field(default=None, max_length=128)
    password: str = Field(min_length=1, max_length=256)


class LoginResponse(User):
    pass
