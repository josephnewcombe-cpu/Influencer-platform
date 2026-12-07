import logging
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import auth, routes
from app.config import get_settings
from app.integrations.gemini import ModelError

log = logging.getLogger(__name__)

WEB_DIST = Path(__file__).resolve().parents[2] / "web" / "dist"


@asynccontextmanager
async def lifespan(_: FastAPI):
    if get_settings().jobs == "queue":
        from app.worker.app import app as worker

        async with worker.open_async():
            yield
    else:
        yield


def create_app() -> FastAPI:
    app = FastAPI(title="Creator testing platform", version="0.1.0", lifespan=lifespan)
    app.include_router(routes.router, prefix="/api")
    app.include_router(auth.router, prefix="/api")
    # Meta sends the browser (and its own callbacks) here, so these live outside /api too.
    app.add_api_route("/auth/google/callback", auth.google_callback)
    app.add_api_route("/auth/meta/callback", auth.meta_callback)
    app.add_api_route("/auth/meta/fake-dialog", auth.fake_dialog)
    app.add_api_route("/auth/meta/data-deletion", auth.meta_data_deletion, methods=["POST"])
    app.add_api_route("/auth/meta/deauthorize", auth.meta_deauthorize, methods=["POST"])

    @app.middleware("http")
    async def same_origin_writes(request: Request, call_next):
        """Refuse writes a browser sends from another site. The session cookie is SameSite=Lax,
        which already keeps it off cross-site POSTs; this is a second lock on the same door.
        Requests with no Origin (Meta's callbacks, scripts, the worker) are not browsers."""
        origin = request.headers.get("origin")
        if origin and request.method not in ("GET", "HEAD", "OPTIONS"):
            allowed = {urlsplit(get_settings().public_base_url).netloc, request.headers.get("host")}
            if urlsplit(origin).netloc not in allowed:
                return JSONResponse({"detail": "Cross-site request refused."}, status_code=403)
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(ModelError)
    async def model_unavailable(_: Request, exc: ModelError):
        log.error("model call failed: %s", exc)
        return JSONResponse({"detail": "The writing assistant is busy. Try again in a moment."}, status_code=502)

    if WEB_DIST.exists():
        app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

        @app.exception_handler(StarletteHTTPException)
        async def spa_fallback(request: Request, exc: StarletteHTTPException):
            # Unknown non-API GETs get the web app, so deep links like /tests/<id> work.
            path = request.url.path
            if exc.status_code == 404 and request.method == "GET" and not path.startswith("/api"):
                file = WEB_DIST / path.lstrip("/")
                if path != "/" and file.is_file() and WEB_DIST in file.resolve().parents:
                    return FileResponse(file)
                return FileResponse(WEB_DIST / "index.html")
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)

    return app


app = create_app()
