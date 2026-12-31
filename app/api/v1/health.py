import asyncio

from asyncpg import PostgresError  # type: ignore[import-untyped]
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from app.repositories.health import database_ready

router = APIRouter()


class Health(BaseModel):
    status: str
    ready: bool


@router.get("/health", operation_id="getHealth")
async def health(request: Request) -> Health:
    try:
        async with asyncio.timeout(2):
            if await database_ready(request.app.state.engine):
                return Health(status="ok", ready=True)
    except (TimeoutError, OSError, SQLAlchemyError, PostgresError):
        pass
    raise HTTPException(503)
