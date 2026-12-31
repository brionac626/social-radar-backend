import json
import logging
import time
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from app.api.v1.health import router
from app.core.config import Settings
from app.db.session import engine_for

log = logging.getLogger("radar")
log.addHandler(logging.StreamHandler())
log.propagate = False


def error(status: int) -> JSONResponse:
    code, message = {
        503: ("DATABASE_UNAVAILABLE", "資料庫暫時無法使用"),
        404: ("NOT_FOUND", "找不到資源"),
        405: ("METHOD_NOT_ALLOWED", "不支援的請求方法"),
        422: ("INVALID_QUERY", "請求參數錯誤"),
    }.get(status, ("INTERNAL_ERROR", "伺服器錯誤"))
    return JSONResponse({"code": code, "message": message}, status_code=status)


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or Settings()
    log.setLevel(cfg.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.engine = engine_for(cfg)
        try:
            yield
        finally:
            await app.state.engine.dispose()

    api = FastAPI(title=cfg.app_name, version=cfg.app_version, lifespan=lifespan)
    api.include_router(router, prefix="/api/v1")

    @api.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return error(exc.status_code)

    @api.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        return error(422)

    @api.middleware("http")
    async def trace(request: Request, call_next):
        rid = str(uuid4())
        start = time.monotonic()
        try:
            response = await call_next(request)
        except Exception:  # noqa: BLE001 - redact unexpected errors at HTTP boundary
            response = error(500)
        response.headers["X-Request-ID"] = rid
        log.info(
            json.dumps(
                {
                    "request_id": rid,
                    "status": response.status_code,
                    "method": request.method,
                    "elapsed_ms": round(1000 * (time.monotonic() - start)),
                }
            )
        )
        return response

    api.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_methods=["GET"],
        expose_headers=["X-Request-ID"],
    )
    return api


if __name__ == "__main__":
    import uvicorn

    cfg = Settings()
    uvicorn.run(create_app(cfg), host=cfg.app_host, port=cfg.app_port, access_log=False)
