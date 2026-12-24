"""Small in-memory sliding-window rate limiter.

ponytail: state lives in this process only, like the WebSocket manager. With
several workers each one keeps its own counts; move this to Redis if the app
is ever scaled out.
"""
import ipaddress
import os
import time
from collections import defaultdict, deque
from typing import Deque, Dict

from fastapi import HTTPException, Request, status

from app.core.config import settings


class RateLimiter:
    def __init__(self, max_calls: int, window_secs: int, message: str = "Too many requests. Please wait and try again."):
        self.max_calls = max_calls
        self.window_secs = window_secs
        self.message = message
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        """Records one call for `key`; raises 429 once the window is full."""
        now = time.monotonic()
        hits = self._hits[key]
        while hits and now - hits[0] > self.window_secs:
            hits.popleft()
        if len(hits) >= self.max_calls:
            retry_after = int(self.window_secs - (now - hits[0])) + 1
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=self.message,
                headers={"Retry-After": str(retry_after)},
            )
        hits.append(now)
        # Drop idle keys so the dict cannot grow without bound.
        if len(self._hits) > 10_000:
            for k in [k for k, v in self._hits.items() if not v or now - v[-1] > self.window_secs]:
                del self._hits[k]

    def reset(self, key: str) -> None:
        self._hits.pop(key, None)


def client_ip(request: Request) -> str:
    # On Render every request arrives through its proxy. Cloudflare overwrites this
    # header, so visitors cannot fake it (they can fake X-Forwarded-For). Anywhere
    # else the header is untrusted and ignored. Render sets RENDER itself.
    if os.environ.get("RENDER"):
        real_ip = request.headers.get("cf-connecting-ip")
        if real_ip:
            return real_ip
    return request.client.host if request.client else "unknown"


def is_college_ip(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(addr in ipaddress.ip_network(net, strict=False) for net in settings.COLLEGE_NETWORKS)


def check_register_limit(request: Request) -> None:
    ip = client_ip(request)
    (college_register_limiter if is_college_ip(ip) else register_limiter).check(ip)


# Shared limiters
login_limiter = RateLimiter(max_calls=10, window_secs=300)     # per IP + email
register_limiter = RateLimiter(max_calls=5, window_secs=3600)  # per IP
college_register_limiter = RateLimiter(max_calls=300, window_secs=3600)  # campus Wi-Fi shares one IP
copilot_limiter = RateLimiter(max_calls=20, window_secs=60)    # per user or IP
chat_limiter = RateLimiter(max_calls=30, window_secs=60)       # per user or IP
support_limiter = RateLimiter(max_calls=10, window_secs=3600)  # per user
# Per user, not per IP: campus Wi-Fi shares one IP. Stops join-cancel-join loops.
join_limiter = RateLimiter(
    max_calls=5, window_secs=3600,
    message="You can take at most 5 tokens per hour. Please try again later.",
)
