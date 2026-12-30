"""Every error leaves the API in the shape described in docs/api-contract.md, section 1."""

import logging

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from mcp_servers.complaint.store import ServiceUnavailable


log = logging.getLogger(__name__)
MAX_BODY = 16 * 1024 * 1024  # three photos of 5 MB, plus the text
STATUS = {"wrong_login": 401, "not_logged_in": 401, "not_allowed": 403, "not_found": 404, "wrong_state": 409,
          "already_decided": 409, "busy_try_again": 409, "photo_too_large": 413, "photo_type": 415,
          "invalid_input": 422, "server_error": 500, "service_down": 503}


class ApiError(Exception):
    def __init__(self, code, message, fields=None):
        super().__init__(message)
        self.code, self.message, self.fields = code, message, fields


def error_response(code, message, fields=None):
    return JSONResponse({"error": {"code": code, "message": message, "fields": fields}}, STATUS[code])


def invalid_input(fields):
    if fields.get("description") == "Required":
        return ApiError("invalid_input", "Please describe the problem.", fields)
    return ApiError("invalid_input", "Please check the highlighted fields.", fields)


async def on_api_error(request, error):
    return error_response(error.code, error.message, error.fields)


async def on_validation_error(request, error):
    """FastAPI's own checks: a missing field, a wrong type or an unknown filter value."""
    # loc is ("body", "description") or ("body", "photos", 0). The second part is the field.
    fields = {str(problem["loc"][1]): "Required" if problem["type"] == "missing" else problem["msg"]
              for problem in error.errors() if len(problem["loc"]) > 1}
    return await on_api_error(request, invalid_input(fields))


async def on_http_error(request, error):
    """Errors raised by the framework itself: an unknown address, or a form it cannot read."""
    if error.status_code in (404, 405):
        return error_response("not_found", "This does not exist.")
    return error_response("invalid_input", "The request could not be read.", {})


async def on_outage(request, error):
    log.error("A service is down: %s", error)
    return error_response("service_down", "FixFlow is not available right now. Please try again in a few minutes.")


def add_error_handlers(app):
    app.add_exception_handler(ApiError, on_api_error)
    app.add_exception_handler(RequestValidationError, on_validation_error)
    app.add_exception_handler(HTTPException, on_http_error)
    app.add_exception_handler(ServiceUnavailable, on_outage)
    app.add_exception_handler(ConnectionError, on_outage)


class SafetyNet:
    """Refuses oversized requests before reading them, and hides the details of unexpected errors."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        length = headers.get(b"content-length", b"0")
        # A chunked request does not say how large it is. Browsers do not send forms that way.
        if b"transfer-encoding" in headers or not length.isdigit() or int(length) > MAX_BODY:
            return await error_response("photo_too_large", "Each photo can be at most 5 MB.")(scope, receive, send)

        started = False

        async def remember(message):
            nonlocal started
            started = True
            await send(message)

        try:
            await self.app(scope, receive, remember)
        except Exception:
            log.exception("Unexpected error in %s %s", scope["method"], scope["path"])
            if started:
                raise
            await error_response("server_error", "Something went wrong. Please try again.")(scope, receive, send)
