"""Process-local HTTP isolation and bounded control-plane resources."""

import asyncio
import logging
import shutil
import socket
import sqlite3
import uuid
from contextlib import asynccontextmanager, closing, nullcontext
from datetime import datetime, timezone
from pathlib import Path

import uvicorn

logger = logging.getLogger(__name__)


class LoopbackServer(uvicorn.Server):
    def capture_signals(self):
        return nullcontext()


@asynccontextmanager
async def loopback_listener(app):
    """Run the tools on a private port without adding routes to the public app."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        host, port = listener.getsockname()
        config = uvicorn.Config(
            app,
            host=host,
            port=port,
            lifespan="off",
            access_log=False,
            proxy_headers=False,
            timeout_keep_alive=2,
            timeout_graceful_shutdown=5,
            limit_concurrency=64,
        )
        server = LoopbackServer(config)
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(5):
                while not server.started:
                    if task.done():
                        await task
                        raise RuntimeError("Sandbox HTTP listener stopped during startup")
                    await asyncio.sleep(0.01)
            yield f"http://{host}:{port}"
        finally:
            server.should_exit = True
            await task


class BoundedRequestBody:
    """Limit POST bodies before FastAPI reads and parses them, including streamed bodies."""

    def __init__(self, app, response, *, limit=16_384):
        self.app = app
        self.response = response
        self.limit = limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return

        body = bytearray()
        try:
            async with asyncio.timeout(5):
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        return
                    chunk = message.get("body", b"")
                    if len(body) + len(chunk) > self.limit:
                        await self.reject(scope, receive, send)
                        return
                    body.extend(chunk)
                    if not message.get("more_body", False):
                        break
        except TimeoutError:
            await self.reject(scope, receive, send)
            return

        delivered = False

        async def bounded_receive():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, bounded_receive, send)

    async def reject(self, scope, receive, send):
        response = self.response(422, "INVALID_REQUEST", "Request body exceeded size or time limits")
        response.headers["Cache-Control"] = "no-store"
        await response(scope, receive, send)


def expire_sessions(control_path: Path, data_dir: Path, *, batch=8):
    """Remove a bounded batch of expired sessions after their active runs have ended."""
    sessions_dir = data_dir / "sessions"
    if sessions_dir.resolve() != sessions_dir:
        raise OSError("Session storage path must not redirect outside its configured directory")

    with closing(sqlite3.connect(control_path, timeout=5)) as connection, connection:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("BEGIN IMMEDIATE")
        stale = connection.execute(
            """SELECT s.id FROM sessions AS s
            WHERE s.expires_at <= ? AND NOT EXISTS (
                SELECT 1 FROM runs AS r
                WHERE r.session_id = s.id AND r.status IN ('queued', 'running')
            ) ORDER BY s.expires_at LIMIT ?""",
            (datetime.now(timezone.utc).isoformat(), batch),
        ).fetchall()
        for (session_id,) in stale:
            if str(uuid.UUID(session_id)) != session_id:
                raise ValueError("Session storage ID is not canonical")
            target = sessions_dir / session_id
            if target.resolve() != target:
                raise OSError("Session storage path must not redirect to another directory")
            if target.exists():
                shutil.rmtree(target)
            connection.execute("DELETE FROM sessions WHERE id = ?", (session_id,))


async def cleanup_expired_sessions(control_path: Path, data_dir: Path):
    while True:
        try:
            await asyncio.to_thread(expire_sessions, control_path, data_dir)
        except (OSError, ValueError, sqlite3.Error):
            logger.exception("Expired session cleanup failed")
        await asyncio.sleep(10)
