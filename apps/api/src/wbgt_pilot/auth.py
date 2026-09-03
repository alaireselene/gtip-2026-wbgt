import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from pwdlib import PasswordHash

SESSION_TTL_SECONDS = 8 * 60 * 60
SESSION_IDLE_TTL_SECONDS = 30 * 60
MAX_LOGIN_FAILURES = 5
LOGIN_WINDOW_SECONDS = 60


@dataclass(frozen=True, slots=True)
class AuthenticatedSession:
    token: str
    username: str


@dataclass(frozen=True, slots=True)
class IssuedSession:
    session_token: str
    csrf_token: str


class SessionStore:
    def __init__(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(data_dir / "auth.sqlite3", check_same_thread=False)
        self._lock = threading.Lock()
        with self._connection:
            self._connection.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    csrf_hash TEXT NOT NULL,
                    username TEXT NOT NULL,
                    last_seen_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL
                )
                """
            )
            columns = {row[1] for row in self._connection.execute("PRAGMA table_info(sessions)")}
            if "last_seen_at" not in columns:
                self._connection.execute(
                    "ALTER TABLE sessions ADD COLUMN last_seen_at INTEGER NOT NULL DEFAULT 0"
                )

    def issue(self, username: str) -> IssuedSession:
        session_token = secrets.token_urlsafe(32)
        csrf_token = secrets.token_urlsafe(32)
        now = int(time.time())
        expires_at = now + SESSION_TTL_SECONDS
        with self._lock, self._connection:
            self._connection.execute("DELETE FROM sessions WHERE username = ?", (username,))
            self._connection.execute(
                """
                INSERT INTO sessions (token_hash, csrf_hash, username, last_seen_at, expires_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (self._digest(session_token), self._digest(csrf_token), username, now, expires_at),
            )
        return IssuedSession(session_token=session_token, csrf_token=csrf_token)

    def get(self, session_token: str) -> AuthenticatedSession | None:
        with self._lock:
            session = self._connection.execute(
                "SELECT username, last_seen_at, expires_at FROM sessions WHERE token_hash = ?",
                (self._digest(session_token),),
            ).fetchone()
        if session is None:
            return None

        username, last_seen_at, expires_at = session
        now = int(time.time())
        if expires_at > now and last_seen_at + SESSION_IDLE_TTL_SECONDS > now:
            with self._lock, self._connection:
                self._connection.execute(
                    "UPDATE sessions SET last_seen_at = ? WHERE token_hash = ?",
                    (now, self._digest(session_token)),
                )
            return AuthenticatedSession(token=session_token, username=username)

        self.revoke(session_token)
        return None

    def csrf_matches(self, session_token: str, csrf_token: str) -> bool:
        with self._lock:
            session = self._connection.execute(
                "SELECT csrf_hash FROM sessions WHERE token_hash = ?",
                (self._digest(session_token),),
            ).fetchone()
        return session is not None and hmac.compare_digest(session[0], self._digest(csrf_token))

    def revoke(self, session_token: str) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                "DELETE FROM sessions WHERE token_hash = ?", (self._digest(session_token),)
            )

    @staticmethod
    def _digest(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()


class LoginRateLimiter:
    def __init__(self) -> None:
        self._attempts: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def allows(self, client_address: str) -> bool:
        with self._lock:
            now = time.monotonic()
            attempts = [
                attempt
                for attempt in self._attempts.get(client_address, [])
                if attempt > now - LOGIN_WINDOW_SECONDS
            ]
            self._attempts[client_address] = attempts
            return len(attempts) < MAX_LOGIN_FAILURES

    def record_failure(self, client_address: str) -> None:
        with self._lock:
            self._attempts.setdefault(client_address, []).append(time.monotonic())

    def reset(self, client_address: str) -> None:
        with self._lock:
            self._attempts.pop(client_address, None)


class AuthService:
    def __init__(self, username: str, password: str, session_store: SessionStore) -> None:
        self._username = username
        self._password_hash = PasswordHash.recommended()
        self._supervisor_hash = self._password_hash.hash(password)
        self._sessions = session_store
        self._rate_limiter = LoginRateLimiter()

    def login(self, username: str, password: str, client_address: str) -> IssuedSession | None:
        if not self._rate_limiter.allows(client_address):
            raise LoginThrottledError

        password_matches = self._password_hash.verify(password, self._supervisor_hash)
        username_matches = hmac.compare_digest(username, self._username)
        if not password_matches or not username_matches:
            self._rate_limiter.record_failure(client_address)
            return None

        self._rate_limiter.reset(client_address)
        return self._sessions.issue(self._username)

    def session(self, session_token: str) -> AuthenticatedSession | None:
        return self._sessions.get(session_token)

    def csrf_matches(self, session: AuthenticatedSession, csrf_token: str) -> bool:
        return self._sessions.csrf_matches(session.token, csrf_token)

    def logout(self, session: AuthenticatedSession) -> None:
        self._sessions.revoke(session.token)


class LoginThrottledError(Exception):
    pass
