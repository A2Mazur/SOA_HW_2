from __future__ import annotations

import json
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.security import parse_user_from_header

logger = logging.getLogger("api")


def _mask_sensitive(value: Any) -> Any:
    if isinstance(value, dict):
        masked = {}
        for key, item in value.items():
            if "password" in key.lower():
                masked[key] = "***"
            else:
                masked[key] = _mask_sensitive(item)
        return masked
    if isinstance(value, list):
        return [_mask_sensitive(item) for item in value]
    return value


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):  # type: ignore[override]
        request_id = str(uuid.uuid4())
        start = time.time()
        request_body = None

        if request.method in {"POST", "PUT", "DELETE"}:
            body_bytes = await request.body()
            request._body = body_bytes  # type: ignore[attr-defined]
            if body_bytes:
                try:
                    raw = json.loads(body_bytes.decode("utf-8"))
                    request_body = _mask_sensitive(raw)
                except Exception:
                    request_body = "<non-json-body>"

        user = parse_user_from_header(request.headers.get("authorization"))
        user_id = user.id if user else None

        response: Response = await call_next(request)

        duration_ms = int((time.time() - start) * 1000)
        log_entry = {
            "request_id": request_id,
            "method": request.method,
            "endpoint": request.url.path,
            "status_code": response.status_code,
            "duration_ms": duration_ms,
            "user_id": user_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        if request_body is not None:
            log_entry["request_body"] = request_body

        logger.info(json.dumps(log_entry, ensure_ascii=False))
        response.headers["X-Request-Id"] = request_id
        return response
