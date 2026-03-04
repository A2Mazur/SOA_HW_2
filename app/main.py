from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import yaml

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.exceptions import ApiError
from app.middleware import RequestLoggingMiddleware
from generated.api import router as api_router
from generated.models import ErrorResponse

logging.basicConfig(level=logging.INFO, format="%(message)s")

app = FastAPI(title="Marketplace API", version="1.0.0")
app.add_middleware(RequestLoggingMiddleware)
app.include_router(api_router)

OPENAPI_PATH = Path(__file__).resolve().parents[1] / "openapi" / "openapi.yaml"


def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    spec_text = OPENAPI_PATH.read_text(encoding="utf-8")
    app.openapi_schema = yaml.safe_load(spec_text)
    return app.openapi_schema


app.openapi = custom_openapi


@app.exception_handler(ApiError)
async def api_error_handler(request: Request, exc: ApiError):
    payload = ErrorResponse(error_code=exc.error_code, message=exc.message, details=exc.details)
    return JSONResponse(status_code=exc.status_code, content=payload.model_dump())


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    details = []
    for err in exc.errors():
        loc = ".".join(str(x) for x in err.get("loc", []))
        details.append({"field": loc, "message": err.get("msg")})
    payload = ErrorResponse(
        error_code="VALIDATION_ERROR",
        message="Validation error",
        details={"errors": details},
    )
    return JSONResponse(status_code=400, content=payload.model_dump())


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    payload = ErrorResponse(error_code="INTERNAL_ERROR", message="Internal server error")
    return JSONResponse(status_code=500, content=payload.model_dump())
