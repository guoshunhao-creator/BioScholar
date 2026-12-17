"""密码哈希与 JWT 令牌管理

使用 Python 标准库 hashlib (PBKDF2-SHA256) 做密码哈希，
避免 bcrypt / passlib 的第三方库兼容性问题。
"""

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta

from jose import jwt, JWTError

# PBKDF2 配置
PBKDF2_ITERATIONS = 260_000  # OWASP 2023 推荐值
SALT_LENGTH = 16  # 字节

# JWT 配置
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_HOURS = 72  # 3 天


def _get_secret_key() -> str:
    """从环境变量读取 JWT 密钥，缺省自动生成"""
    key = os.getenv("JWT_SECRET_KEY")
    if not key:
        key = secrets.token_urlsafe(32)
        os.environ["JWT_SECRET_KEY"] = key
    return key


def hash_password(plain: str) -> str:
    """密码哈希 (PBKDF2-SHA256)

    返回格式: pbkdf2:sha256:iterations$salt_hex$hash_hex
    """
    salt = os.urandom(SALT_LENGTH)
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        plain.encode("utf-8"),
        salt,
        PBKDF2_ITERATIONS,
    )
    return f"pbkdf2:sha256:{PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password(plain: str, hashed: str) -> bool:
    """验证密码，支持 PBKDF2 格式"""
    try:
        if not hashed.startswith("pbkdf2:"):
            return False
        # 解析: pbkdf2:sha256:iterations$salt_hex$hash_hex
        header, rest = hashed.split("$", 1)
        salt_hex, hash_hex = rest.split("$", 1)
        iterations = int(header.rsplit(":", 1)[1])
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
        dk = hashlib.pbkdf2_hmac(
            "sha256",
            plain.encode("utf-8"),
            salt,
            iterations,
        )
        return hmac.compare_digest(dk, expected)
    except (ValueError, IndexError):
        return False


def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    """生成 JWT 令牌"""
    to_encode = data.copy()
    expire = datetime.utcnow() + (expires_delta or timedelta(hours=ACCESS_TOKEN_EXPIRE_HOURS))
    to_encode["exp"] = expire
    return jwt.encode(to_encode, _get_secret_key(), algorithm=ALGORITHM)


def decode_token(token: str) -> dict | None:
    """解析 JWT 令牌，失败返回 None"""
    try:
        return jwt.decode(token, _get_secret_key(), algorithms=[ALGORITHM])
    except JWTError:
        return None
