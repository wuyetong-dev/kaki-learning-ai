"""柿子智学的课堂、伴学对话和个人学习档案。"""

import asyncio
import logging
import os
import sqlite3
from contextlib import asynccontextmanager, suppress
from datetime import datetime

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from edu import catalog_admin, dialogue, identity, operations, product, progress, schedule, store, usage
from edu.routers import router


def run_schedule() -> None:
    with store.db(write=True) as c:
        schedule.process_due(c, datetime.now())


async def scheduler() -> None:
    while True:
        await asyncio.sleep(10)
        try:
            await asyncio.to_thread(run_schedule)
        except sqlite3.Error as error:
            logging.getLogger(__name__).warning("预约检查失败，稍后重试 (%s)", type(error).__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await asyncio.to_thread(store.init_db)
    await asyncio.to_thread(product.init_db)
    await asyncio.to_thread(usage.init_db)
    await asyncio.to_thread(operations.init_db)
    await asyncio.to_thread(dialogue.init_db)
    await asyncio.to_thread(run_schedule)
    task = asyncio.create_task(scheduler())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(
    title="柿子智学 · 学习服务", docs_url="/api/edu/docs", openapi_url="/api/edu/openapi.json",
    lifespan=lifespan,
)
app.middleware("http")(identity.session_middleware)
app.include_router(identity.router, prefix="/api/edu")
app.include_router(product.events, prefix="/api/edu")
app.include_router(product.router)
app.include_router(usage.router)
app.include_router(operations.router)
app.include_router(operations.student, prefix="/api/edu")
app.include_router(catalog_admin.router)
app.include_router(progress.router, prefix="/api/edu")
app.include_router(dialogue.router, prefix="/api/edu")
app.include_router(router, prefix="/api/edu")


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    # Pydantic 原始错误信息可能包含密码或学生原文。
    return JSONResponse({"detail": "请检查填写的内容和格式。"}, status_code=422)


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "version": "kaki-edu-2", "isolated": bool(os.getenv("KAKI_DATA_DIR"))}


@app.get("/")
def root() -> dict[str, str]:
    return {"service": "柿子智学学习服务", "api": "/api/edu/health"}
