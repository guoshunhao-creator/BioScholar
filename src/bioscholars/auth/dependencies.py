"""FastAPI 依赖注入：认证与权限"""

from fastapi import Depends, HTTPException, Header
from sqlalchemy.orm import Session

from bioscholars.auth.database import get_db
from bioscholars.auth.models import User
from bioscholars.auth.security import decode_token


async def get_current_user(
    authorization: str | None = Header(None),
    db: Session = Depends(get_db),
) -> User:
    """从 Authorization header 解析 JWT，返回当前用户"""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "未提供认证令牌")

    token = authorization[7:]  # 去掉 "Bearer " 前缀
    payload = decode_token(token)
    if not payload:
        raise HTTPException(401, "令牌无效或已过期")

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(401, "令牌格式错误")

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(401, "用户不存在")

    return user


async def get_admin_user(
    user: User = Depends(get_current_user),
) -> User:
    """要求管理员权限"""
    if user.role != "admin":
        raise HTTPException(403, "需要管理员权限")
    return user
