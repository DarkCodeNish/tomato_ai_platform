"""OpenAI-compatible error types and FastAPI exception handlers."""

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


class ErrorDetail(BaseModel):
    """OpenAI-compatible error detail object."""

    message: str
    type: str
    param: str | None = None
    code: str | None = None


class ErrorResponse(BaseModel):
    """OpenAI-compatible error envelope."""

    error: ErrorDetail


class GatewayError(Exception):
    """Base exception for all API Gateway errors."""

    def __init__(
        self,
        message: str,
        status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR,
        error_type: str = "api_error",
        code: str | None = None,
        param: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.error_type = error_type
        self.code = code
        self.param = param


class AuthenticationError(GatewayError):
    """Raised when Bearer API key is missing or invalid."""

    def __init__(self, message: str = "Invalid or missing API key.") -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_401_UNAUTHORIZED,
            error_type="invalid_request_error",
            code="invalid_api_key",
        )


class UnknownModelError(GatewayError):
    """Raised when the requested model cannot be resolved."""

    def __init__(self, model: str) -> None:
        super().__init__(
            message=f"Model '{model}' is not supported or not registered.",
            status_code=status.HTTP_400_BAD_REQUEST,
            error_type="invalid_request_error",
            code="model_not_found",
            param="model",
        )


class ProviderError(GatewayError):
    """Raised when an upstream LLM provider fails."""

    def __init__(self, message: str, status_code: int = status.HTTP_502_BAD_GATEWAY) -> None:
        super().__init__(
            message=message,
            status_code=status_code,
            error_type="upstream_error",
            code="provider_error",
        )


class GatewayTimeoutError(GatewayError):
    """Raised when an upstream LLM request exceeds the configured timeout."""

    def __init__(self, timeout_seconds: float) -> None:
        super().__init__(
            message=f"Upstream provider timed out after {timeout_seconds:.1f}s.",
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            error_type="timeout_error",
            code="request_timeout",
        )


class RateLimitOrBudgetError(GatewayError):
    """Raised when RPM rate limit, token limit, or INR budget is exceeded."""

    def __init__(self, message: str, code: str = "rate_limit_exceeded") -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            error_type="rate_limit_error",
            code=code,
        )


def register_exception_handlers(app: FastAPI) -> None:
    """Register OpenAI-compatible exception handlers on the FastAPI app."""

    @app.exception_handler(GatewayError)
    async def handle_gateway_error(_request: Request, exc: GatewayError) -> JSONResponse:
        payload = ErrorResponse(
            error=ErrorDetail(
                message=exc.message,
                type=exc.error_type,
                param=exc.param,
                code=exc.code,
            )
        )
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        payload = ErrorResponse(
            error=ErrorDetail(
                message=f"Invalid request: {exc.errors()}",
                type="invalid_request_error",
                code="invalid_request",
            )
        )
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=payload.model_dump(),
        )
