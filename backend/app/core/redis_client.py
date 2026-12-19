import asyncio
import json
import time
import uuid
from collections import defaultdict
from typing import Any, AsyncIterator

import redis.asyncio as aioredis

from app.core.config import get_settings


class InMemoryRedisFallback:
    """Thread/async-safe in-memory Redis substitute for isolated unit tests."""

    def __init__(self) -> None:
        self._kv: dict[str, tuple[str, float | None]] = {}
        self._sets: dict[str, set[str]] = defaultdict(set)
        self._zsets: dict[str, list[float]] = defaultdict(list)
        self._channels: dict[str, list[asyncio.Queue[str]]] = defaultdict(list)
        self._lock = asyncio.Lock()

    def _purge_expired(self, key: str) -> None:
        item = self._kv.get(key)
        if item and item[1] is not None and time.time() > item[1]:
            del self._kv[key]

    async def get(self, key: str) -> str | None:
        async with self._lock:
            self._purge_expired(key)
            item = self._kv.get(key)
            return item[0] if item else None

    async def set(
        self, key: str, value: str, *, ex: int | None = None, nx: bool = False
    ) -> bool:
        async with self._lock:
            self._purge_expired(key)
            if nx and key in self._kv:
                return False
            exp = (time.time() + ex) if ex is not None else None
            self._kv[key] = (str(value), exp)
            return True

    async def delete(self, *keys: str) -> int:
        async with self._lock:
            count = 0
            for k in keys:
                if k in self._kv:
                    del self._kv[k]
                    count += 1
            return count

    async def incr(self, key: str) -> int:
        async with self._lock:
            self._purge_expired(key)
            cur = int(self._kv[key][0]) if key in self._kv else 0
            exp = self._kv[key][1] if key in self._kv else None
            nxt = cur + 1
            self._kv[key] = (str(nxt), exp)
            return nxt

    async def decr(self, key: str) -> int:
        async with self._lock:
            self._purge_expired(key)
            cur = int(self._kv[key][0]) if key in self._kv else 0
            exp = self._kv[key][1] if key in self._kv else None
            nxt = max(0, cur - 1)
            self._kv[key] = (str(nxt), exp)
            return nxt

    async def expire(self, key: str, seconds: int) -> bool:
        async with self._lock:
            if key in self._kv:
                val, _ = self._kv[key]
                self._kv[key] = (val, time.time() + seconds)
                return True
            return False

    async def getdel(self, key: str) -> str | None:
        async with self._lock:
            self._purge_expired(key)
            item = self._kv.pop(key, None)
            return item[0] if item else None

    async def publish(self, channel: str, message: str) -> int:
        queues = list(self._channels.get(channel, []))
        for q in queues:
            await q.put(message)
        return len(queues)

    async def subscribe_events(self, channel: str) -> AsyncIterator[str]:
        q: asyncio.Queue[str] = asyncio.Queue()
        self._channels[channel].append(q)
        try:
            while True:
                msg = await q.get()
                yield msg
        finally:
            if q in self._channels[channel]:
                self._channels[channel].remove(q)

    async def ping(self) -> bool:
        return True

    async def aclose(self) -> None:
        return None


_redis_client: Any = None


def get_redis() -> Any:
    global _redis_client
    if _redis_client is None:
        settings = get_settings()
        _redis_client = aioredis.from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
        )
    return _redis_client


async def ensure_redis_available() -> Any:
    """
    Verify Redis connectivity at API/worker startup.
    In development mode, falls back cleanly to InMemoryRedisFallback if no Redis server is running locally.
    In production, raises so misconfigured deployments fail closed.
    """
    global _redis_client
    client = get_redis()
    if isinstance(client, InMemoryRedisFallback):
        return client
    try:
        await client.ping()
        return client
    except Exception:
        if get_settings().app_env == "development":
            try:
                await client.aclose()
            except Exception:
                pass
            _redis_client = InMemoryRedisFallback()
            return _redis_client
        raise


def set_redis_override(client: Any) -> None:
    """Override Redis client (for tests)."""
    global _redis_client
    _redis_client = client


async def publish_run_event(run_id: str, event: dict[str, Any]) -> None:
    client = get_redis()
    payload = json.dumps({"run_id": run_id, "ts": time.time(), **event}, default=str)
    try:
        await client.publish(f"run_events:{run_id}", payload)
    except Exception:
        # Live streaming should not crash core orchestration if Redis Pub/Sub is unavailable
        pass


async def is_kill_switch_enabled() -> bool:
    client = get_redis()
    try:
        val = await client.get("system:kill_switch")
        return val == "1"
    except Exception:
        return False


async def set_kill_switch(enabled: bool) -> None:
    client = get_redis()
    await client.set("system:kill_switch", "1" if enabled else "0")


async def acquire_idempotency_lock(key: str, ttl_seconds: int = 86400) -> bool:
    client = get_redis()
    return bool(await client.set(f"idem:{key}", "1", ex=ttl_seconds, nx=True))


async def issue_stream_ticket(run_id: str, user_id: str, role: str, ttl_seconds: int = 30) -> str:
    client = get_redis()
    ticket = uuid.uuid4().hex
    value = json.dumps({"run_id": run_id, "user_id": user_id, "role": role})
    await client.set(f"stream_ticket:{ticket}", value, ex=ttl_seconds)
    return ticket


async def consume_stream_ticket(ticket: str) -> dict[str, str] | None:
    client = get_redis()
    raw = await client.getdel(f"stream_ticket:{ticket}")
    if not raw:
        return None
    return json.loads(raw)


async def subscribe_run_events(run_id: str) -> AsyncIterator[str]:
    client = get_redis()
    channel = f"run_events:{run_id}"
    if isinstance(client, InMemoryRedisFallback):
        async for msg in client.subscribe_events(channel):
            yield msg
        return

    pubsub = client.pubsub()
    await pubsub.subscribe(channel)
    try:
        while True:
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            if message and message.get("type") == "message":
                yield str(message["data"])
            else:
                await asyncio.sleep(0.05)
    finally:
        await pubsub.unsubscribe(channel)
        await pubsub.aclose()
