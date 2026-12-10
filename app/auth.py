"""账号、Argon2 密码与可撤销服务端会话；权限不取自客户端。"""
import hashlib
import os
import secrets
import sqlite3
from datetime import timedelta
from uuid import uuid4

from fastapi import Request
from pwdlib import PasswordHash
from pydantic import BaseModel, ConfigDict, Field

from app.core import Account, DomainError
from app.seed import now_utc
from app.store import Store


class LoginInput(BaseModel):
    """输入用户名与密码；长度或额外字段不合法时拒绝请求。"""
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{2,63}$")
    password: str = Field(min_length=10, max_length=128)


class RegisterInput(LoginInput):
    """注册仅接收显示名称，不能选择岗位或绑定现有客户身份。"""
    name: str = Field(min_length=1, max_length=40)


class Auth:
    """SQLite 保存密码摘要及会话摘要；原始密码和 cookie 不写入日志。"""

    def __init__(self, store: Store, config: dict):
        """输入存储与配置，准备哈希算法；数据库表在 initialize 中创建。"""
        self.store, self.config = store, config
        self.hasher = PasswordHash.recommended()
        self.dummy_hash = self.hasher.hash(secrets.token_urlsafe(24))
        self.demo_catalog = []

    def initialize(self):
        """幂等创建账号表；显式演示模式下初始化独立公开凭证，兼容旧环境变量初始化。"""
        with self.store.connection() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL, name TEXT NOT NULL, role TEXT NOT NULL, label TEXT NOT NULL, password_hash TEXT NOT NULL, created_at TEXT NOT NULL)")
            conn.execute("CREATE TABLE IF NOT EXISTS sessions (token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), expires_at TEXT NOT NULL)")
            conn.execute("CREATE INDEX IF NOT EXISTS sessions_expiry ON sessions(expires_at)")
            conn.execute("CREATE TABLE IF NOT EXISTS auth_attempts (bucket TEXT NOT NULL, created_at TEXT NOT NULL)")
            conn.execute("CREATE INDEX IF NOT EXISTS attempts_bucket ON auth_attempts(bucket, created_at)")
            conn.execute("CREATE TABLE IF NOT EXISTS public_demo_users (user_id TEXT PRIMARY KEY REFERENCES users(id))")
        if self.config["auth"]["demo_accounts_enabled"]:
            self.initialize_demo_accounts()
        else:
            with self.store.connection() as conn:
                conn.execute("DELETE FROM sessions WHERE user_id IN (SELECT user_id FROM public_demo_users)")
        password = os.environ.get(self.config["auth"]["demo_password_env"])
        if password:
            if len(password) < 10:
                raise ValueError("演示岗位密码至少 10 个字符")
            for account in self.config["accounts"]:
                self.create_user(account["id"], password, Account.model_validate(account), skip_existing=True)

    def initialize_demo_accounts(self):
        """显式演示模式下创建各岗位独立凭证；已有账号密码不一致时保留原账号，不公开其密码。"""
        passwords = self.config["auth"]["demo_passwords"]
        values = [passwords[account["id"]] for account in self.config["accounts"]]
        if len(values) != len(set(values)) or any(not 10 <= len(value) <= 128 for value in values):
            raise ValueError("各角色演示密码必须独立且为 10–128 字符")
        for account in self.config["accounts"]:
            actor, password = Account.model_validate(account), passwords[account["id"]]
            self.create_user(actor.id, password, actor, skip_existing=True)
            with self.store.connection() as conn:
                row = conn.execute("SELECT * FROM users WHERE username=?", (actor.id,)).fetchone()
            if not row or row["id"] != actor.id or row["role"] != actor.role or not self.hasher.verify(password, row["password_hash"]):
                continue  # 不重置或公开管理员自行创建的真实密码。
            with self.store.connection() as conn:
                conn.execute("INSERT OR IGNORE INTO public_demo_users VALUES (?)", (actor.id,))
            self.demo_catalog.append({**actor.model_dump(), "username": actor.id, "password": password})

    def demo_accounts(self) -> dict:
        """返回显式启用的公开角色体验账号；默认关闭时不暴露账号密码。"""
        enabled = self.config["auth"]["demo_accounts_enabled"]
        return {"enabled": enabled, "accounts": [dict(account) for account in self.demo_catalog] if enabled else []}

    def create_user(self, username: str, password: str, actor: Account, *, skip_existing: bool = False):
        """输入可信岗位或注册客户，创建账号；重复用户名返回 409，不覆盖原密码。"""
        username = username.lower()
        with self.store.connection() as conn:
            if skip_existing and conn.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
                return
        digest = self.hasher.hash(password)
        try:
            with self.store.connection() as conn:
                conn.execute("INSERT INTO users VALUES (?, ?, ?, ?, ?, ?, ?)",
                             (actor.id, username, actor.name, actor.role, actor.label, digest, now_utc().isoformat()))
        except sqlite3.IntegrityError:
            if not skip_existing:
                raise DomainError(409, "USERNAME_TAKEN", "用户名已被使用") from None

    def limit(self, request: Request, operation: str):
        """输入请求与操作，预占短时请求额度；过量返回 429，避免暴力尝试和哈希资源耗尽。"""
        address = request.client.host if request.client else "unknown"
        bucket = hashlib.sha256(f"{operation}:{address}".encode()).hexdigest()
        now = now_utc()
        cutoff = (now - timedelta(minutes=15)).isoformat()
        with self.store.connection() as conn:
            conn.execute("DELETE FROM auth_attempts WHERE created_at < ?", (cutoff,))
            count = conn.execute("SELECT COUNT(*) FROM auth_attempts WHERE bucket=?", (bucket,)).fetchone()[0]
            if count >= self.config["auth"]["attempts_per_15_minutes"]:
                raise DomainError(429, "RATE_LIMITED", "操作过于频繁，请稍后重试")
            conn.execute("INSERT INTO auth_attempts VALUES (?, ?)", (bucket, now.isoformat()))

    def register(self, body: RegisterInput, request: Request) -> tuple[Account, str]:
        """注册独立客户并创建会话；不能借注册访问预置客户订单或获得内部岗位。"""
        self.limit(request, "register")
        name = body.name.strip()
        if not name:
            raise DomainError(422, "INVALID_NAME", "请填写显示名称")
        actor = Account(id=f"USR-{uuid4().hex}", name=name, role="customer", label="客户")
        self.create_user(body.username, body.password, actor)
        return actor, self.new_session(actor.id)

    def login(self, body: LoginInput, request: Request) -> tuple[Account, str]:
        """核验用户名与 Argon2 密码，返回公开身份与新会话；失败统一返回 401。"""
        self.limit(request, "login")
        with self.store.connection() as conn:
            row = conn.execute("SELECT users.*,public_demo_users.user_id AS public_demo FROM users LEFT JOIN public_demo_users ON users.id=public_demo_users.user_id WHERE username=?", (body.username.lower(),)).fetchone()
        valid = self.hasher.verify(body.password, row["password_hash"] if row else self.dummy_hash)
        if not row or not valid or (row["public_demo"] and not self.config["auth"]["demo_accounts_enabled"]):
            raise DomainError(401, "INVALID_CREDENTIALS", "用户名或密码错误")
        actor = Account.model_validate(dict(row))
        return actor, self.new_session(actor.id)

    def new_session(self, user_id: str) -> str:
        """为账号创建随机会话；数据库仅保存摘要和失效时间。"""
        token = secrets.token_urlsafe(32)
        expires = now_utc() + timedelta(hours=self.config["auth"]["session_hours"])
        with self.store.connection() as conn:
            conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now_utc().isoformat(),))
            conn.execute("INSERT INTO sessions VALUES (?, ?, ?)", (hashlib.sha256(token.encode()).hexdigest(), user_id, expires.isoformat()))
        return token

    def actor(self, token: str | None) -> Account:
        """按有效会话恢复服务端账号；过期、伪造及已退出的会话返回 401。"""
        if token:
            with self.store.connection() as conn:
                row = conn.execute("SELECT users.*,public_demo_users.user_id AS public_demo FROM sessions JOIN users ON users.id=sessions.user_id LEFT JOIN public_demo_users ON users.id=public_demo_users.user_id WHERE token_hash=? AND expires_at>?",
                                   (hashlib.sha256(token.encode()).hexdigest(), now_utc().isoformat())).fetchone()
            if row and (not row["public_demo"] or self.config["auth"]["demo_accounts_enabled"]):
                return Account.model_validate(dict(row))
        raise DomainError(401, "UNAUTHENTICATED", "请先登录")

    def logout(self, token: str | None):
        """撤销当前会话；重复退出幂等成功，不影响其他浏览器会话。"""
        if token:
            with self.store.connection() as conn:
                conn.execute("DELETE FROM sessions WHERE token_hash=?", (hashlib.sha256(token.encode()).hexdigest(),))


def check_origin(request: Request):
    """校验浏览器写请求来源；拒绝跨站请求，Cookie 写操作必须携带同源自定义头。"""
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        origin = request.headers.get("origin")
        expected = request.app.state.config["auth"].get("public_origin") or str(request.base_url).rstrip("/")
        if (origin and origin.rstrip("/") != expected) or request.headers.get("sec-fetch-site") == "cross-site":
            raise DomainError(403, "CROSS_ORIGIN", "不接受跨站写入请求")
        if request.cookies.get("guixu_session") and request.headers.get("x-requested-with") != "guixu":
            raise DomainError(403, "CSRF_REJECTED", "请从系统页面重新提交")
