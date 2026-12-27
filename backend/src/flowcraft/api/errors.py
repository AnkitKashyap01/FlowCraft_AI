from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException


class ApiError(HTTPException):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(status, message)
        self.code = code


def install_errors(app: FastAPI) -> None:
    @app.middleware("http")
    async def request_id(request: Request, call_next):
        request.state.request_id = uuid4().hex
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        return response

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException):
        return JSONResponse(
            status_code=error.status_code,
            headers=error.headers,
            content={
                "code": getattr(error, "code", f"http_{error.status_code}"),
                "message": str(error.detail),
                "field_errors": [],
                "request_id": request.state.request_id,
            },
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={
                "code": "invalid_request",
                "message": "Review the highlighted fields.",
                "field_errors": [
                    {
                        "field": ".".join(map(str, issue["loc"])),
                        "message": issue["type"].replace("_", " "),
                    }
                    for issue in error.errors()
                ],
                "request_id": request.state.request_id,
            },
        )
