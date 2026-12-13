"""Session-scoped optional Adaption run commentary endpoint."""

from uuid import UUID

from fastapi import APIRouter, Header, Request
from fastapi.concurrency import run_in_threadpool

from .service import AdaptionError, AdaptionAnalysis

_PATH = "/api/v1/sessions/{session_id}/runs/{run_id}/analysis/adaption"


def create_router(get_analyst, authorize, error):
    router = APIRouter()

    async def call(analyst: AdaptionAnalysis, session_id: str, run_id: str):
        try:
            return await analyst.analyze(session_id, run_id)
        except AdaptionError as exc:
            raise error(exc.status, exc.code, exc.message) from None
        except OSError:
            raise error(503, "STORAGE_UNAVAILABLE", "Analysis storage is temporarily unavailable") from None

    @router.post(_PATH)
    async def analyze(request: Request, session_id: UUID, run_id: UUID,
                      authorization: str | None = Header(default=None)):
        sid, rid = str(session_id), str(run_id)
        await run_in_threadpool(authorize, request, sid, authorization)
        return await call(get_analyst(request), sid, rid)

    return router
