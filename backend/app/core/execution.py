"""Per-process admission control for blocking database operations."""
import asyncio
from collections.abc import Callable
from contextvars import ContextVar, copy_context
from uuid import uuid4
from typing import TypeVar

import anyio
from sqlalchemy.orm import Session, sessionmaker

T = TypeVar("T")


# Correlate pool checkouts with a request without storing credentials or URLs.
request_context = ContextVar("database_request", default=None)


class DatabaseRequestContext:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in {"http", "websocket"}:
            return await self.app(scope, receive, send)
        token = request_context.set((uuid4().hex, scope))
        try:
            await self.app(scope, receive, send)
        finally:
            request_context.reset(token)


class DatabaseBusy(Exception):
    pass


class DatabaseExecution:
    def __init__(self, factory: sessionmaker, limit: int, wait_seconds: float):
        self.factory = factory
        self.slots = asyncio.Semaphore(limit)
        self.wait_seconds = wait_seconds
        self.active = set()

    async def run(self, operation: Callable[..., T], *args) -> T:
        try:
            async with asyncio.timeout(self.wait_seconds):
                await self.slots.acquire()
        except TimeoutError:
            raise DatabaseBusy from None
        loop = asyncio.get_running_loop()
        try:
            worker = loop.run_in_executor(None, copy_context().run, operation, *args)
        except BaseException:
            self.slots.release()
            raise
        self.active.add(worker)

        def finished(future):
            self.active.discard(future)
            self.slots.release()
            if not future.cancelled():
                future.exception()

        worker.add_done_callback(finished)
        try:
            return await asyncio.shield(worker)
        except asyncio.CancelledError:
            # Finish this caller's own checkout before its handler unregisters.
            # AnyIO cancel scopes can issue cancellation at every await.
            with anyio.CancelScope(shield=True):
                await asyncio.gather(asyncio.shield(worker), return_exceptions=True)
            raise

    async def session(self, operation: Callable[[Session], T]) -> T:
        def execute():
            # Service methods own their write commits. Session.close rolls back
            # remaining reads and failed transactions before releasing the slot.
            with self.factory() as db:
                return operation(db)

        return await self.run(execute)

    async def drain(self):
        await asyncio.gather(*tuple(self.active), return_exceptions=True)
