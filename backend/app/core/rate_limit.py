import time
from fastapi import Request, Response
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.core.redis_client import get_redis


async def api_rate_limit_middleware(request: Request, call_next) -> Response:
    """
    Per-IP / per-route-group Redis rate limiter (Security §2.3).
    Skips healthcheck and CORS preflight OPTIONS requests.
    """
    path = request.url.path
    if request.method == "OPTIONS" or path == "/api/v1/health" or not path.startswith("/api/v1"):
        return await call_next(request)

    settings = get_settings()
    client_ip = request.client.host if request.client else "unknown"
    is_webhook = path.startswith("/api/v1/webhooks")
    limit = (
        settings.webhook_rate_limit_per_minute
        if is_webhook
        else settings.api_rate_limit_per_minute
    )
    bucket = int(time.time() // 60)
    scope = "webhook" if is_webhook else "api"
    key = f"ratelimit:{scope}:{client_ip}:{bucket}"

    try:
        redis = get_redis()
        current = int(await redis.incr(key))
        if current == 1:
            await redis.expire(key, 65)
        remaining = max(0, limit - current)
        if current > limit:
            return JSONResponse(
                status_code=429,
                content={"detail": f"Rate limit exceeded ({limit}/min for {scope})"},
                headers={
                    "Retry-After": "60",
                    "X-RateLimit-Limit": str(limit),
                    "X-RateLimit-Remaining": "0",
                },
            )
    except Exception:
        remaining = limit

    response = await call_next(request)
    response.headers["X-RateLimit-Limit"] = str(limit)
    response.headers["X-RateLimit-Remaining"] = str(remaining)
    return response
