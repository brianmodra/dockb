"""Application factory — builds a configured FastAPI instance.

Call ``create_app()`` to get a FastAPI app with all routers and middleware
registered.  Service wiring is handled separately by ``composition.wire()``.
"""

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from neo4j.exceptions import ConnectionAcquisitionTimeoutError

from dockb.controllers.admin import router as admin_router
from dockb.controllers.ai import router as ai_router
from dockb.controllers.app_state import router as app_state_router
from dockb.controllers.auth import get_current_admin, get_current_user
from dockb.controllers.auth import router as auth_router
from dockb.controllers.chapters import router as chapters_router
from dockb.controllers.documents import router as documents_router
from dockb.controllers.exports import router as exports_router
from dockb.controllers.glossary import router as glossary_router
from dockb.controllers.history import router as history_router
from dockb.controllers.imports import router as imports_router
from dockb.controllers.mcp_mint import router as mcp_mint_router
from dockb.controllers.mentions import router as mentions_router
from dockb.controllers.notifications import router as notifications_router
from dockb.controllers.paragraphs import router as paragraphs_router
from dockb.controllers.proofreading import router as proofreading_router
from dockb.controllers.related_paragraphs import router as related_paragraphs_router
from dockb.controllers.sentences import router as sentences_router
from dockb.controllers.utterances import router as utterances_router
from dockb.controllers.voices import router as voices_router
from dockb.controllers.word_notes import router as word_notes_router
from dockb.editor_shell import mount_editor_shell
from dockb.timing import TimingMiddleware

# The manuscript routers serve the editor and are gated on the session identity.
# `auth` stays open — it is how a caller obtains a session — and `app_state`
# carries the gate on its own routes, because each needs the resolved username.
# `get_current_user` raises 401 when no valid cookie is presented, and 403 when
# the account must change its password first (README_auth.md §7).
_authenticated = (Depends(get_current_user),)


def _database_busy(_request: Request, _error: Exception) -> JSONResponse:
    """Answer a request that waited too long for a database connection."""
    return JSONResponse({"detail": "database_busy"}, status_code=503, headers={"Retry-After": "5"})


def create_app() -> FastAPI:
    """Create and return a FastAPI application with all routers and middleware."""
    application = FastAPI(title="DockB")
    application.add_middleware(GZipMiddleware, minimum_size=500)
    application.add_middleware(TimingMiddleware)
    application.add_exception_handler(ConnectionAcquisitionTimeoutError, _database_busy)
    application.include_router(documents_router, dependencies=_authenticated)
    application.include_router(auth_router)
    application.include_router(app_state_router)
    application.include_router(chapters_router, dependencies=_authenticated)
    application.include_router(paragraphs_router, dependencies=_authenticated)
    application.include_router(sentences_router, dependencies=_authenticated)
    application.include_router(history_router, dependencies=_authenticated)
    application.include_router(notifications_router, dependencies=_authenticated)
    application.include_router(imports_router, dependencies=_authenticated)
    application.include_router(ai_router, dependencies=_authenticated)
    application.include_router(proofreading_router, dependencies=_authenticated)
    application.include_router(word_notes_router, dependencies=_authenticated)
    application.include_router(glossary_router, dependencies=_authenticated)
    application.include_router(exports_router, dependencies=_authenticated)
    application.include_router(mentions_router, dependencies=_authenticated)
    application.include_router(related_paragraphs_router, dependencies=_authenticated)
    application.include_router(utterances_router, dependencies=_authenticated)
    application.include_router(voices_router, dependencies=_authenticated)
    application.include_router(admin_router, dependencies=(Depends(get_current_admin),))
    # The MCP mint route is the operator's, not the editor's: gated by the
    # server's own secret (not a session), and answered by the live in-memory
    # issuer this process holds.
    application.include_router(mcp_mint_router)
    # The editor is served from here rather than loaded from file://, so it is
    # same-origin with /api. That is what lets the SameSite=Strict session cookie
    # reach the manuscript routes, and it means no CORS grant is needed — or
    # wanted: one for the file:// "null" origin would let any local file page
    # read the API as the signed-in user. Mounted last, and under its own
    # prefix, so it cannot shadow a route above.
    mount_editor_shell(application)
    return application
