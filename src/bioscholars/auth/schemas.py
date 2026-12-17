"""Pydantic 请求/响应模型"""

from pydantic import BaseModel


class RegisterRequest(BaseModel):
    username: str
    password: str
    display_name: str
    department_id: int | None = None


class LoginRequest(BaseModel):
    username: str
    password: str


class UserInfo(BaseModel):
    id: str
    username: str
    display_name: str
    department_id: int | None
    department_name: str | None
    role: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserInfo


class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str


class AdminResetPasswordRequest(BaseModel):
    new_password: str


class UpdateRoleRequest(BaseModel):
    role: str  # "admin" / "user"


class DepartmentCreate(BaseModel):
    name: str


class DepartmentInfo(BaseModel):
    id: int
    name: str
