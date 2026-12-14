import logging
import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from routers import bookmarks, collections, tags, search, import_, export_, files, brain, data
from routers import browser_sync
from security import (API_TOKEN, EXTENSION_TOKEN, EXTENSION_ORIGINS, has_valid_api_token,
                      has_valid_extension_token, is_trusted_extension_origin)

logger = logging.getLogger(__name__)
MAX_REQUEST_BYTES = 100 * 1024 * 1024
# Backups carry every bookmark's Reader text, so a large library's backup
# outgrows the general limit (~9k read bookmarks reach 100 MB). Only the
# restore routes, which validate the whole document before touching data, may
# receive bodies this large.
MAX_RESTORE_REQUEST_BYTES = 2 * 1024 * 1024 * 1024
RESTORE_PATH = "/api/data/restore"


def request_byte_limit(path: str) -> int:
    if path == RESTORE_PATH or path.startswith(RESTORE_PATH + "/"):
        return MAX_RESTORE_REQUEST_BYTES
    return MAX_REQUEST_BYTES

APP_VERSION = "1.6.0"

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Let sync route handlers (worker threads) hand coroutines to this loop.
    from services import background
    background.capture_loop()
    # Ensure the database schema is up to date before serving requests.
    # Covers fresh installs and pulling a version with new migrations.
    from alembic.config import Config
    from alembic import command
    from services.backup_service import run_daily_backup, backup_before_migration
    from database import DB_PATH
    cfg = Config("alembic.ini")

    # Was there an existing database before we touched it? (engine.connect()
    # below would create an empty file, so capture this first.)
    db_existed = DB_PATH.exists()

    # Take a guaranteed snapshot right before the schema actually changes on an
    # EXISTING database, regardless of the daily throttle — so a bad migration
    # is never unrecoverable. Fresh installs have nothing to protect. Detection
    # must never block startup.
    try:
        from alembic.script import ScriptDirectory
        from alembic.runtime.migration import MigrationContext
        from database import engine
        script = ScriptDirectory.from_config(cfg)
        with engine.connect() as conn:
            current = MigrationContext.configure(conn).get_current_revision()
        if db_existed and current != script.get_current_head():
            backup_before_migration()
    except Exception as exc:
        logger.warning("Pre-migration backup detection failed: %s", exc)

    # Routine daily safety net (independent of migrations).
    run_daily_backup()
    command.upgrade(cfg, "head")
    # Libraries from before the vectors got their own file still hold the old
    # table. Hand it over once; a failure only costs semantic search until the
    # next start, never the library.
    try:
        from database import engine, VECTOR_DB_PATH
        from services import vector_relocation
        if vector_relocation.has_legacy_table(engine):
            await asyncio.to_thread(vector_relocation.relocate_in_child, DB_PATH, VECTOR_DB_PATH)
    except Exception as exc:
        logger.warning("Moving the semantic-search vectors failed: %s", exc)
    # Resume only work that was already queued or interrupted. The migration
    # marks untouched legacy bookmarks as not_requested, so upgrades never
    # trigger an unexpected full-library crawl.
    try:
        from services import bookmark_enrichment_service
        released = bookmark_enrichment_service.release_stored_notices()
        if released:
            logger.info("Released %d stored page notices for another Reader attempt", released)
        resumed = bookmark_enrichment_service.resume_pending()
        if resumed:
            logger.info("Resumed enrichment for %d bookmarks", resumed)
    except Exception as exc:
        logger.warning("Bookmark enrichment resume failed: %s", exc)
    # Permanently remove bookmarks that have sat in the Trash past the
    # retention window (best-effort — must never block startup).
    try:
        from database import SessionLocal
        from services import bookmark_service
        db = SessionLocal()
        try:
            bookmark_service.purge_expired(db)
        finally:
            db.close()
    except Exception as exc:
        logger.warning("Expired-trash cleanup failed: %s", exc)
    # A login-started app may stay alive for days. Backups must not depend on
    # restarting the backend. Do not count this idle timer as library work.
    async def periodic_backup():
        while True:
            await asyncio.sleep(60 * 60)
            await asyncio.to_thread(run_daily_backup)
    backup_task = asyncio.create_task(periodic_backup())
    # Exit with the Mac app instead of lingering as an orphan on port 8080.
    from services import parent_watchdog
    stop_watchdog = parent_watchdog.start_parent_watchdog()
    try:
        yield
    finally:
        if stop_watchdog is not None:
            stop_watchdog.set()
        backup_task.cancel()
        await asyncio.gather(backup_task, return_exceptions=True)


app = FastAPI(title="Gyrus API", version=APP_VERSION, lifespan=lifespan)
from services.request_limits import RequestSizeMiddleware
app.add_middleware(RequestSizeMiddleware, limit=lambda path: request_byte_limit(path))
from services.maintenance import MaintenanceMiddleware
app.add_middleware(MaintenanceMiddleware)


@app.middleware("http")
async def block_cross_site_origin(request: Request, call_next):
    """Reject requests from web pages — a localhost CSRF guard.

    CORS stops a malicious site from *reading* our responses, but not from
    firing state-changing "simple" requests (no preflight) at the backend
    running on 127.0.0.1 — e.g. a one-line `fetch()` to /api/data/factory-reset
    could wipe everything. CORS can't prevent the side effect; we must.

    The native app sends no Origin header. Browser requests are accepted only
    from the fixed Gyrus extension ID and must carry its short-lived API token.
    """
    origin = request.headers.get("origin")
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > request_byte_limit(request.url.path):
                return JSONResponse(status_code=413, content={"detail": "Request body is too large"})
        except ValueError:
            return JSONResponse(status_code=400, content={"detail": "Invalid Content-Length"})
    if origin:
        if not is_trusted_extension_origin(origin):
            return JSONResponse(status_code=403, content={"detail": "Cross-site request blocked"})
    # Token-exempt paths — each for a concrete reason, do not extend casually:
    #   OPTIONS                     CORS preflight carries no custom headers.
    #   /health                     Startup probe before the app knows a token.
    #   /api/auth/extension-token   Pairing route; guarded by Origin instead
    #                               (see the endpoint) — it cannot require the
    #                               very token it hands out.
    #   /api/browser-sync/snapshot  Uses its own folder-specific code and Origin.
    #   /api/files/*                Favicons, OG images and design screenshots
    #                               are rendered by SwiftUI AsyncImage and
    #                               URLSession.data(from:), neither of which can
    #                               attach a header. Read-only static files.
    #                               Favicon names are guessable (a hash of the
    #                               site's host), so a web page could otherwise
    #                               probe which sites are bookmarked; every
    #                               response therefore carries
    #                               Cross-Origin-Resource-Policy: same-origin
    #                               (routers/files.py), which stops browsers
    #                               from exposing them to other origins.
    if (
        request.method == "OPTIONS"
        or request.url.path in {"/health", "/api/auth/extension-token"}
        or (request.method == "POST" and request.url.path == browser_sync.SNAPSHOT_PATH)
        or request.url.path.startswith("/api/files/")
    ):
        return await call_next(request)
    token = request.headers.get("x-gyrus-token")
    if has_valid_extension_token(token):
        if request.method != "POST" or request.url.path != "/api/bookmarks":
            return JSONResponse(status_code=403, content={"detail": "Extension route not allowed"})
    elif not has_valid_api_token(token) or origin:
        return JSONResponse(status_code=401, content={"detail": "Invalid API token"})
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=list(EXTENSION_ORIGINS),
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-Gyrus-Token"],
)


@app.post("/api/auth/extension-token")
def extension_token(request: Request):
    # Chrome MV3 omits Origin on GETs to host_permissions URLs, but always
    # sends it on POST. Pairing must be POST so we can verify the fixed ID.
    if not is_trusted_extension_origin(request.headers.get("origin")):
        return JSONResponse(status_code=403, content={"detail": "Cross-site request blocked"})
    return {"token": EXTENSION_TOKEN}

app.include_router(bookmarks.router)
app.include_router(collections.router)
app.include_router(tags.router)
app.include_router(search.router)
app.include_router(import_.router)
app.include_router(export_.router)
app.include_router(browser_sync.router)
app.include_router(files.router)
app.include_router(brain.router)
app.include_router(data.router)


# The app polls these to decide whether the backend is alive. They do no I/O,
# so they run directly on the event loop: a plain `def` would need a free
# threadpool worker, and those can all be waiting on SQLite's busy timeout.
@app.get("/health")
async def health():
    return {"status": "ok", "version": APP_VERSION}


@app.get("/api/ready")
async def ready():
    # Unlike /health, this passes the native token guard.
    return {"status": "ok", "service": "gyrus", "version": APP_VERSION}
