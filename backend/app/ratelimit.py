import time
from collections import defaultdict, deque
from uuid import UUID

from fastapi import Depends, HTTPException

from app.auth import get_current_user


class SlidingWindowLimiter:
    """Per-key sliding window. In-memory: per process, resets on restart."""

    def __init__(self, max_requests: int, window_seconds: int):
        self.max = max_requests
        self.window = window_seconds
        self._hits: dict[UUID, deque] = defaultdict(deque)

    def check(self, key: UUID) -> None:
        now = time.monotonic()
        hits = self._hits[key]
        while hits and now - hits[0] >= self.window:
            hits.popleft()
        if len(hits) >= self.max:
            retry = int(self.window - (now - hits[0])) + 1
            raise HTTPException(
                status_code=429,
                detail="Too many requests. Try again shortly.",
                headers={"Retry-After": str(retry)},
            )
        hits.append(now)


chat_limiter = SlidingWindowLimiter(max_requests=20, window_seconds=60)


async def limit_chat(user_id: UUID = Depends(get_current_user)) -> UUID:
    chat_limiter.check(user_id)
    return user_id