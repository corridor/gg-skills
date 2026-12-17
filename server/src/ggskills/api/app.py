"""The web API: serves /api/* and /auth/* only (the web app is separate)."""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.middleware.sessions import SessionMiddleware

from ggskills.api import auth, catalog, chats, finder, game, signin, siwc
from ggskills.api.auth import GitHubOAuth, Sessionmaker
from ggskills.api.signin import GoogleOAuth
from ggskills.chats.files import FileStore
from ggskills.config import Settings
from ggskills.finder.agent import SkillFinder
from ggskills.harness.registry import harnesses, local_harnesses
from ggskills.mail import Mailer
from ggskills.moderation import Moderator
from ggskills.siwc.oauth import SIWCClient

MIN_SECRET_KEY_CHARS = 32
SESSION_COOKIE = "ggs"
SESSION_S = 90 * 24 * 60 * 60


def create_app(
    settings: Settings,
    sessionmaker: Sessionmaker,
    moderator: Moderator,
    files: FileStore,
    github_oauth: GitHubOAuth,
    *,
    google_oauth: GoogleOAuth | None = None,
    mailer: Mailer | None = None,
    siwc_client: SIWCClient | None = None,
    skill_finder: SkillFinder | None = None,
) -> FastAPI:
    if len(settings.secret_key) < MIN_SECRET_KEY_CHARS:
        raise ValueError(
            f"GGSKILLS_SECRET_KEY must be at least {MIN_SECRET_KEY_CHARS} characters: it signs the session cookie"
        )
    registry = harnesses(settings)
    local = local_harnesses(settings)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.secret_key,
        session_cookie=SESSION_COOKIE,
        same_site="lax",
        # counted from the last visit, so someone who plays now and then stays signed in
        max_age=SESSION_S,
        https_only=settings.public_url.startswith("https://"),
    )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        # 422 is kept for moderation rejections; a malformed request is a 400
        fields = sorted({".".join(str(part) for part in error.get("loc", ())) for error in exc.errors()})
        return JSONResponse({"error": "invalid_request", "fields": fields}, status_code=400)

    app.include_router(auth.router(settings, sessionmaker, github_oauth))
    app.include_router(signin.router(settings, sessionmaker, google_oauth, mailer))
    app.include_router(siwc.router(settings, sessionmaker, siwc_client or SIWCClient(settings)))
    app.include_router(
        catalog.router(sessionmaker, registry, siwc_enabled=settings.siwc_enabled, local_harnesses=local)
    )
    app.include_router(game.router(sessionmaker))
    app.include_router(finder.router(settings, sessionmaker, skill_finder))
    app.include_router(chats.router(settings, sessionmaker, moderator, files, registry, local))
    return app
