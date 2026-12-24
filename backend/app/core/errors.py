"""RFC 7807 Problem Details exception handlers."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


def _problem_response(
    *,
    status_code: int,
    title: str,
    detail: str,
    instance: str,
    error_type: str = "about:blank",
    errors: list[dict[str, Any]] | None = None,
    request_id: str | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {
        "type": error_type,
        "title": title,
        "status": status_code,
        "detail": detail,
        "instance": instance,
    }
    if errors is not None:
        body["errors"] = errors
    if request_id is not None:
        body["request_id"] = request_id
    return JSONResponse(
        status_code=status_code,
        content=body,
        media_type="application/problem+json",
        headers=headers,
    )


def register_error_handlers(app: FastAPI) -> None:
    """Attach RFC 7807 handlers to the FastAPI application."""

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request,
        exc: StarletteHTTPException,
    ) -> JSONResponse:
        return _problem_response(
            status_code=exc.status_code,
            title=str(exc.detail) if exc.status_code < 500 else "HTTP Error",
            detail=str(exc.detail),
            instance=str(request.url.path),
            error_type=f"https://insighted.local/errors/http-{exc.status_code}",
            request_id=getattr(request.state, "request_id", None),
            headers=dict(exc.headers) if exc.headers else None,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        formatted_errors = [
            {
                "field": ".".join(str(part) for part in err.get("loc", [])),
                "code": err.get("type", "validation_error"),
                "message": err.get("msg", "Invalid value"),
            }
            for err in exc.errors()
        ]
        return _problem_response(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            title="Validation Error",
            detail="Request validation failed.",
            instance=str(request.url.path),
            error_type="https://insighted.local/errors/validation-error",
            errors=formatted_errors,
            request_id=getattr(request.state, "request_id", None),
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, _exc: Exception) -> JSONResponse:
        return _problem_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            title="Internal Server Error",
            detail="An unexpected server error occurred.",
            instance=str(request.url.path),
            error_type="https://insighted.local/errors/internal-error",
            request_id=getattr(request.state, "request_id", None),
        )
