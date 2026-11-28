from pydantic import BaseModel
from typing import Literal

RoleType = Literal["admin", "controller", "specialist", "viewer"]

class User(BaseModel):
    user_id: str
    username: str
    display_name: str
    role: RoleType

class LoginRequest(BaseModel):
    role: RoleType
    password: str

class LoginResponse(BaseModel):
    user_id: str
    display_name: str
    role: RoleType
    token: str
