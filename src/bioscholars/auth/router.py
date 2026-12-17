"""认证与用户管理 API 路由"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from bioscholars.auth.database import get_db
from bioscholars.auth.models import User, Department
from bioscholars.auth.security import hash_password, verify_password, create_access_token
from bioscholars.auth.schemas import (
    RegisterRequest, LoginRequest, TokenResponse, UserInfo,
    ChangePasswordRequest, AdminResetPasswordRequest,
    UpdateRoleRequest, DepartmentCreate, DepartmentInfo,
)
from bioscholars.auth.dependencies import get_current_user, get_admin_user

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _user_to_info(user: User) -> UserInfo:
    """将 ORM 用户对象转为响应模型"""
    return UserInfo(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        department_id=user.department_id,
        department_name=user.department.name if user.department else None,
        role=user.role,
    )


@router.post("/register", response_model=TokenResponse)
async def register(req: RegisterRequest, db: Session = Depends(get_db)):
    """注册新用户。首个注册用户自动成为管理员。"""
    # 检查用户名是否已存在
    existing = db.query(User).filter(User.username == req.username).first()
    if existing:
        raise HTTPException(400, "用户名已存在")

    # 检查部门是否存在
    if req.department_id is not None:
        dept = db.query(Department).filter(Department.id == req.department_id).first()
        if not dept:
            raise HTTPException(400, "部门不存在")

    # 首个用户自动成为管理员
    user_count = db.query(User).count()
    role = "admin" if user_count == 0 else "user"

    user = User(
        username=req.username,
        password_hash=hash_password(req.password),
        display_name=req.display_name,
        department_id=req.department_id,
        role=role,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token({"sub": user.id})
    return TokenResponse(
        access_token=token,
        user=_user_to_info(user),
    )


@router.post("/login", response_model=TokenResponse)
async def login(req: LoginRequest, db: Session = Depends(get_db)):
    """用户登录，返回 JWT 令牌"""
    user = db.query(User).filter(User.username == req.username).first()
    if not user or not verify_password(req.password, user.password_hash):
        raise HTTPException(401, "用户名或密码错误")

    token = create_access_token({"sub": user.id})
    return TokenResponse(
        access_token=token,
        user=_user_to_info(user),
    )


@router.get("/me", response_model=UserInfo)
async def get_me(user: User = Depends(get_current_user)):
    """获取当前登录用户信息"""
    return _user_to_info(user)


@router.put("/me/password")
async def change_password(
    req: ChangePasswordRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """修改当前用户密码"""
    if not verify_password(req.old_password, user.password_hash):
        raise HTTPException(400, "原密码错误")
    user.password_hash = hash_password(req.new_password)
    db.merge(user)
    db.commit()
    return {"ok": True}


# --- 部门管理 ---

@router.get("/departments", response_model=list[DepartmentInfo])
async def list_departments(db: Session = Depends(get_db)):
    """获取所有部门列表（登录即可访问）"""
    depts = db.query(Department).order_by(Department.name).all()
    return [DepartmentInfo(id=d.id, name=d.name) for d in depts]


@router.post("/departments", response_model=DepartmentInfo)
async def create_department(
    req: DepartmentCreate,
    db: Session = Depends(get_db),
    _admin: User = Depends(get_admin_user),
):
    """创建部门（仅管理员）"""
    existing = db.query(Department).filter(Department.name == req.name).first()
    if existing:
        raise HTTPException(400, "部门名称已存在")

    dept = Department(name=req.name)
    db.add(dept)
    db.commit()
    db.refresh(dept)
    return DepartmentInfo(id=dept.id, name=dept.name)


@router.delete("/departments/{dept_id}")
async def delete_department(
    dept_id: int,
    db: Session = Depends(get_db),
    _admin: User = Depends(get_admin_user),
):
    """删除部门（仅管理员）"""
    dept = db.query(Department).filter(Department.id == dept_id).first()
    if not dept:
        raise HTTPException(404, "部门不存在")

    # 将该部门下的用户设为无部门
    db.query(User).filter(User.department_id == dept_id).update({"department_id": None})
    db.delete(dept)
    db.commit()
    return {"ok": True}


# --- 用户管理 ---

@router.get("/users", response_model=list[UserInfo])
async def list_users(
    db: Session = Depends(get_db),
    _admin: User = Depends(get_admin_user),
):
    """获取所有用户列表（仅管理员）"""
    users = db.query(User).order_by(User.created_at).all()
    return [_user_to_info(u) for u in users]


@router.put("/users/{user_id}/role")
async def update_user_role(
    user_id: str,
    req: UpdateRoleRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(get_admin_user),
):
    """修改用户角色（仅管理员）"""
    if req.role not in ("admin", "user"):
        raise HTTPException(400, "role 必须为 admin 或 user")
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise HTTPException(404, "用户不存在")
    if target.id == admin.id:
        raise HTTPException(400, "不能修改自己的角色")
    # 确保系统至少保留一个管理员
    if target.role == "admin" and req.role == "user":
        admin_count = db.query(User).filter(User.role == "admin").count()
        if admin_count <= 1:
            raise HTTPException(400, "系统至少需要保留一个管理员")
    target.role = req.role
    db.merge(target)
    db.commit()
    return {"ok": True, "user": _user_to_info(target)}


@router.put("/users/{user_id}/password")
async def admin_reset_password(
    user_id: str,
    req: AdminResetPasswordRequest,
    db: Session = Depends(get_db),
    _admin: User = Depends(get_admin_user),
):
    """管理员重置用户密码"""
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise HTTPException(404, "用户不存在")
    target.password_hash = hash_password(req.new_password)
    db.merge(target)
    db.commit()
    return {"ok": True}
