"""Bound API traffic and keep browser sessions scoped to their cookies."""

import hashlib
import re
import secrets
from threading import Lock
from time import monotonic

from fastapi import Request, Response
from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from apps.api.config import ServerSettings
from apps.api.telemetry import event

COOKIE = "repomentor_session"


def session(request: Request, response: Response | None = None, *, secure: bool = False) -> str:
    token = request.cookies.get(COOKIE, "")
    if not re.fullmatch(r"[a-f0-9]{64}", token):
        if response is None:
            return ""
        token = secrets.token_hex(32)
        response.set_cookie(
            COOKIE,
            token,
            httponly=True,
            secure=secure,
            samesite="lax",
            max_age=60 * 60 * 24 * 30,
            path="/api",
        )
    return hashlib.sha256(token.encode()).hexdigest()


class RequestLimits:
    def __init__(self, app: ASGIApp, origins: set[str], config: ServerSettings) -> None:
        self.app = app
        self.origins = origins
        self.config = config
        self.lock = Lock()
        self.window = 0
        self.counters: dict[tuple[str, bool], int] = {}
        self.total = 0

    def limited(self, address: str, submit: bool) -> bool:
        now = int(monotonic() // 60)
        with self.lock:
            if now != self.window:
                self.window = now
                self.counters.clear()
                self.total = 0
            key = (address, submit)
            count = self.counters.get(key, 0)
            limit = (
                self.config.submissions_per_minute if submit else self.config.requests_per_minute
            )
            if self.total >= self.config.global_requests_per_minute or count >= limit:
                return True
            self.total += 1
            self.counters[key] = count + 1
            return False

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        request = Request(scope, receive)
        original_send = send
        request_id = secrets.token_hex(16)
        request.state.request_id = request_id
        started = monotonic()

        async def private_response(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "private, no-store"
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Request-ID"] = request_id
                words = scope["path"].split("/")
                route = getattr(scope.get("route"), "path", "unmatched")
                job_id = getattr(request.state, "job_id", None)
                if (
                    job_id is None
                    and len(words) > 3
                    and words[2] in {"jobs", "snapshots"}
                    and re.fullmatch(r"[a-f0-9]{32}", words[3])
                ):
                    job_id = words[3]
                event(
                    self.config.log_events,
                    "http",
                    request_id=request_id,
                    route=route,
                    method=request.method,
                    status=message["status"],
                    job_id=job_id,
                    duration_ms=round((monotonic() - started) * 1000, 2),
                )
            await original_send(message)

        send = private_response
        post = request.method == "POST"
        origin = request.headers.get("origin")
        if (
            post
            and origin
            and origin not in self.origins
            and origin != f"{request.url.scheme}://{request.url.netloc}"
        ):
            await JSONResponse({"detail": "Origin is not allowed."}, 403)(scope, receive, send)
            return
        address = request.client.host if request.client else "unknown"
        if scope["path"] != "/api/health" and self.limited(
            address, post and scope["path"] == "/api/jobs"
        ):
            await JSONResponse(
                {"detail": "Request limit reached. Try again shortly."},
                429,
                headers={"Retry-After": "60"},
            )(scope, receive, send)
            return
        if post:
            length = request.headers.get("content-length")
            if length is not None and (
                not re.fullmatch(r"[0-9]{1,12}", length)
                or int(length) > self.config.request_body_bytes
            ):
                await JSONResponse({"detail": "Request body exceeds the supported size."}, 413)(
                    scope, receive, send
                )
                return
            parts: list[bytes] = []
            size = 0
            async for part in request.stream():
                size += len(part)
                if size > self.config.request_body_bytes:
                    await JSONResponse({"detail": "Request body exceeds the supported size."}, 413)(
                        scope, receive, send
                    )
                    return
                parts.append(part)
            body: bytes | None = b"".join(parts)

            async def replay() -> Message:
                nonlocal body
                if body is None:
                    return await receive()
                message: Message = {"type": "http.request", "body": body, "more_body": False}
                body = None
                return message

            await self.app(scope, replay, send)
        else:
            await self.app(scope, receive, send)
