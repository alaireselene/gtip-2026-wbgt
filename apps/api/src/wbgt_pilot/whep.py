import hashlib
import hmac
import threading
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse
from uuid import uuid4

import httpx

MAX_SIGNAL_BODY_BYTES = 128 * 1024
SESSION_TTL_SECONDS = 8 * 60 * 60


class WhepProxyError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


@dataclass(frozen=True, slots=True)
class WhepResponse:
    status_code: int
    content: bytes
    headers: dict[str, str]


@dataclass(frozen=True, slots=True)
class WhepSession:
    upstream_url: str
    owner_hash: str
    expires_at: float


class WhepSessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, WhepSession] = {}
        self._lock = threading.Lock()

    def create(self, upstream_url: str, owner_token: str) -> str:
        session_id = uuid4().hex
        with self._lock:
            self._purge_expired()
            self._sessions[session_id] = WhepSession(
                upstream_url=upstream_url,
                owner_hash=self._digest(owner_token),
                expires_at=time.monotonic() + SESSION_TTL_SECONDS,
            )
        return session_id

    def resolve(self, session_id: str, owner_token: str) -> str | None:
        with self._lock:
            self._purge_expired()
            session = self._sessions.get(session_id)
            if session is None or not hmac.compare_digest(
                session.owner_hash, self._digest(owner_token)
            ):
                return None
            return session.upstream_url

    def remove(self, session_id: str, owner_token: str) -> str | None:
        with self._lock:
            self._purge_expired()
            session = self._sessions.get(session_id)
            if session is None or not hmac.compare_digest(
                session.owner_hash, self._digest(owner_token)
            ):
                return None
            del self._sessions[session_id]
            return session.upstream_url

    def _purge_expired(self) -> None:
        now = time.monotonic()
        expired = [
            session_id
            for session_id, session in self._sessions.items()
            if session.expires_at <= now
        ]
        for session_id in expired:
            del self._sessions[session_id]

    @staticmethod
    def _digest(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()


class WhepProxy:
    def __init__(
        self,
        *,
        base_url: str,
        camera_path: str,
        reader_user: str | None,
        reader_password: str | None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._endpoint = f"{base_url.rstrip('/')}/{camera_path}/whep"
        self._endpoint_parts = urlparse(self._endpoint)
        self._camera_path = camera_path
        self._auth = (
            httpx.BasicAuth(reader_user, reader_password)
            if reader_user is not None and reader_password is not None
            else None
        )
        self._transport = transport
        self._sessions = WhepSessionStore()

    async def options(self) -> WhepResponse:
        response = await self._request("OPTIONS", self._endpoint)
        if response.status_code < 200 or response.status_code >= 300:
            raise WhepProxyError(self._public_status(response.status_code), "preview unavailable")
        return response

    async def create(self, offer: bytes, owner_token: str) -> WhepResponse:
        self._validate_body(offer)
        upstream = await self._request(
            "POST",
            self._endpoint,
            content=offer,
            headers={"Content-Type": "application/sdp"},
        )
        if upstream.status_code != 201:
            raise WhepProxyError(self._public_status(upstream.status_code), "preview unavailable")
        location = upstream.headers.get("location")
        if location is None:
            raise WhepProxyError(503, "preview unavailable")
        upstream_url = urljoin(self._endpoint, location)
        self._validate_session_url(upstream_url)
        session_id = self._sessions.create(upstream_url, owner_token)
        return WhepResponse(
            status_code=201,
            content=upstream.content,
            headers={
                **self._forward_headers(upstream.headers),
                "Location": f"whep/{session_id}",
                "Cache-Control": "no-store",
            },
        )

    async def patch(
        self,
        session_id: str,
        owner_token: str,
        fragment: bytes,
        if_match: str | None,
    ) -> WhepResponse:
        self._validate_body(fragment)
        upstream_url = self._sessions.resolve(session_id, owner_token)
        if upstream_url is None:
            raise WhepProxyError(404, "preview session not found")
        headers = {"Content-Type": "application/trickle-ice-sdpfrag"}
        if if_match is not None:
            headers["If-Match"] = if_match
        response = await self._request(
            "PATCH", upstream_url, content=fragment, headers=headers
        )
        if response.status_code not in {200, 204}:
            raise WhepProxyError(self._public_status(response.status_code), "preview unavailable")
        return WhepResponse(
            status_code=response.status_code,
            content=response.content,
            headers=self._forward_headers(response.headers),
        )

    async def delete(self, session_id: str, owner_token: str) -> WhepResponse:
        upstream_url = self._sessions.remove(session_id, owner_token)
        if upstream_url is None:
            raise WhepProxyError(404, "preview session not found")
        response = await self._request("DELETE", upstream_url)
        if response.status_code not in {200, 204}:
            raise WhepProxyError(self._public_status(response.status_code), "preview unavailable")
        return WhepResponse(
            status_code=response.status_code,
            content=response.content,
            headers=self._forward_headers(response.headers),
        )

    async def _request(
        self,
        method: str,
        url: str,
        *,
        content: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> WhepResponse:
        try:
            async with httpx.AsyncClient(
                transport=self._transport,
                timeout=httpx.Timeout(10.0, connect=2.0),
                auth=self._auth,
            ) as client:
                response = await client.request(method, url, content=content, headers=headers)
        except httpx.HTTPError:
            raise WhepProxyError(503, "preview unavailable") from None
        return WhepResponse(
            status_code=response.status_code,
            content=response.content,
            headers={key.lower(): value for key, value in response.headers.items()},
        )

    def _validate_session_url(self, url: str) -> None:
        parsed = urlparse(url)
        expected_prefix = f"/{self._camera_path}/whep/"
        try:
            valid_origin = (
                parsed.scheme == self._endpoint_parts.scheme
                and parsed.hostname == self._endpoint_parts.hostname
                and parsed.port == self._endpoint_parts.port
                and parsed.username is None
                and parsed.password is None
            )
        except ValueError:
            valid_origin = False
        if not valid_origin or not parsed.path.startswith(expected_prefix):
            raise WhepProxyError(503, "preview unavailable")

    @staticmethod
    def _validate_body(body: bytes) -> None:
        if not body or len(body) > MAX_SIGNAL_BODY_BYTES:
            raise WhepProxyError(400, "invalid preview signaling payload")

    @staticmethod
    def _forward_headers(headers: dict[str, str]) -> dict[str, str]:
        allowed = {"accept-patch", "content-type", "etag", "link"}
        return {
            key.title(): value
            for key, value in headers.items()
            if key.lower() in allowed
        }

    @staticmethod
    def _public_status(upstream_status: int) -> int:
        if upstream_status in {400, 404}:
            return upstream_status
        return 503
