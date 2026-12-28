from contextlib import asynccontextmanager
import html
from pathlib import Path
import secrets

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import models  # noqa: F401 - register ORM tables with Base.metadata
from app.auth import hash_password
from app.commentary import CommentaryWorker
from app.config import Settings, load_settings
from app.cricket import DEMO_MATCH_ID, TEAMS_BY_MATCH
from app.cycle_cache import CurrentCycleCache
from app.db import Base, make_engine, make_session_factory
from app.demo_match import DEMO_MATCH_SCRIPT
from app.llm import LLMClient
from app.mailer import build_password_reset_mailer
from app.models import User
from app.rate_limit import SlidingWindowRateLimiter
from app.redis_hub import RedisPubSubBridge
from app.routes import ask as ask_routes
from app.routes import auth as auth_routes
from app.routes import chat as chat_routes
from app.routes import health as health_routes
from app.routes import matches as matches_routes
from app.routes import predictions as predictions_routes
from app.routes import ws as ws_routes
from app.simulator import MatchSimulator, get_match_balls_since
from app.summaries import InningsSummaryWorker
from app.ws_hub import WebSocketHub


async def seed_admin(session_factory: async_sessionmaker[AsyncSession], settings: Settings) -> None:
    if not settings.admin_email or not settings.admin_password:
        return
    async with session_factory() as session:
        result = await session.execute(select(User).where(User.email == settings.admin_email))
        existing = result.scalar_one_or_none()
        if existing is None:
            admin = User(
                email=settings.admin_email,
                pw_hash=hash_password(settings.admin_password),
                name=settings.admin_name,
                role="admin",
            )
            session.add(admin)
            await session.commit()


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = make_engine(cfg.database_url)
        session_factory = make_session_factory(engine)
        hub = WebSocketHub(
            max_queue_size=cfg.ws_client_queue_size,
            send_timeout_seconds=cfg.ws_send_timeout_seconds,
        )
        llm = LLMClient(cfg)
        commentary_worker = CommentaryWorker(
            session_factory=session_factory,
            hub=hub,
            llm_client=llm,
            daily_cap=cfg.gemini_daily_cap_commentary,
            batch_size=cfg.commentary_batch_size,
            script=DEMO_MATCH_SCRIPT,
        )
        summary_worker = InningsSummaryWorker(
            session_factory=session_factory,
            hub=hub,
            llm_client=llm,
            script=DEMO_MATCH_SCRIPT,
        )
        cycle_cache = CurrentCycleCache()
        simulator = MatchSimulator(
            session_factory=session_factory,
            hub=hub,
            match_id=DEMO_MATCH_ID,
            interval_seconds=cfg.sim_interval_seconds,
            commentary_worker=commentary_worker,
            summary_worker=summary_worker,
            script=DEMO_MATCH_SCRIPT,
            cycle_cache=cycle_cache,
        )

        app.state.settings = cfg
        app.state.password_reset_mailer = build_password_reset_mailer(cfg)
        app.state.engine = engine
        app.state.session_factory = session_factory
        app.state.cycle_cache = cycle_cache
        app.state.hub = hub
        app.state.simulator = simulator
        app.state.llm = llm
        app.state.commentary_worker = commentary_worker
        app.state.summary_worker = summary_worker
        app.state.chat_rate_limiter = SlidingWindowRateLimiter(max_requests=5, window_seconds=10.0)
        app.state.ask_rate_limiter = SlidingWindowRateLimiter(max_requests=10, window_seconds=60.0)
        app.state.login_fail_limiter = SlidingWindowRateLimiter(max_requests=10, window_seconds=60.0)
        app.state.login_fail_ip_limiter = SlidingWindowRateLimiter(max_requests=30, window_seconds=60.0)
        app.state.signup_rate_limiter = SlidingWindowRateLimiter(max_requests=20, window_seconds=60.0)
        app.state.google_auth_rate_limiter = SlidingWindowRateLimiter(max_requests=30, window_seconds=60.0)
        app.state.password_reset_request_ip_limiter = SlidingWindowRateLimiter(
            max_requests=10, window_seconds=900.0
        )
        app.state.password_reset_request_email_limiter = SlidingWindowRateLimiter(
            max_requests=3, window_seconds=900.0
        )
        app.state.password_reset_confirm_ip_limiter = SlidingWindowRateLimiter(
            max_requests=10, window_seconds=900.0
        )
        app.state.ws_ip_counts = {}

        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await seed_admin(session_factory, cfg)
        await simulator.initialize()
        hub.seed_last_ball_seq(DEMO_MATCH_ID, simulator.last_seq)

        redis_bridge: RedisPubSubBridge | None = None
        if cfg.redis_url:
            async def _recover_missed(match_id: str, since: int) -> list[dict]:
                return await get_match_balls_since(session_factory, match_id, since)

            redis_bridge = RedisPubSubBridge(
                redis_url=cfg.redis_url,
                hub=hub,
                match_ids=TEAMS_BY_MATCH.keys(),
                recover_missed_balls=_recover_missed,
            )
            hub.set_redis_bridge(redis_bridge)
            redis_bridge.start()
        app.state.redis_bridge = redis_bridge

        commentary_worker.start()
        summary_worker.start()
        if cfg.enable_simulator:
            simulator.start()

        try:
            yield
        finally:
            await simulator.stop()
            await summary_worker.stop()
            await commentary_worker.stop()
            if redis_bridge is not None:
                hub.set_redis_bridge(None)
                await redis_bridge.stop()
            await hub.close_all()
            await engine.dispose()

    app = FastAPI(title="Krikbuzz Live", lifespan=lifespan)
    app.state.settings = cfg

    # Security headers compatible with WebSockets, PWA service worker, and Web Speech API.
    # Only allow Google Identity Services origins when GOOGLE_CLIENT_ID is configured.
    # No permissive CORS middleware is registered (same-origin by default).
    def _build_csp(style_nonce: str | None = None) -> str:
        if cfg.google_client_id:
            script_src = "'self' https://accounts.google.com/gsi/client"
            style_src = "'self' https://accounts.google.com/gsi/style"
            if style_nonce:
                style_src = f"{style_src} 'nonce-{style_nonce}'"
            connect_src = "'self' ws: wss: https://accounts.google.com/gsi/"
            frame_src = "https://accounts.google.com/gsi/"
        else:
            script_src = "'self'"
            style_src = "'self'"
            connect_src = "'self' ws: wss:"
            frame_src = "'none'"

        return (
            "default-src 'self'; "
            f"script-src {script_src}; "
            f"style-src {style_src}; "
            "img-src 'self' data:; "
            f"connect-src {connect_src}; "
            f"frame-src {frame_src}; "
            "manifest-src 'self'; "
            "worker-src 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self'"
        )

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        csp_nonce = secrets.token_urlsafe(16) if cfg.google_client_id else None
        request.state.csp_nonce = csp_nonce
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "microphone=(self), geolocation=(), camera=()"
        response.headers["Content-Security-Policy"] = _build_csp(csp_nonce)
        if cfg.env == "production" or request.headers.get("x-forwarded-proto") == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response

    app.include_router(health_routes.router)
    app.include_router(auth_routes.router)
    app.include_router(matches_routes.router)
    app.include_router(predictions_routes.router)
    app.include_router(chat_routes.router)
    app.include_router(ask_routes.router)
    app.include_router(ws_routes.router)

    dist_dir = cfg.frontend_dist_dir.resolve()

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str, request: Request):
        # Never swallow unknown API or WebSocket routes with index.html.
        if full_path == "api" or full_path.startswith("api/") or full_path == "ws":
            raise HTTPException(status_code=404, detail="Not found")

        index_file = dist_dir / "index.html"
        if not index_file.is_file():
            raise HTTPException(status_code=404, detail="Frontend build not found")

        if full_path and full_path != "index.html":
            candidate = (dist_dir / full_path).resolve()
            if _is_within_dir(candidate, dist_dir) and candidate.is_file():
                # Ensure browsers always check for a new service worker deploy.
                headers = {"Cache-Control": "no-cache"} if full_path == "sw.js" else None
                return FileResponse(candidate, headers=headers)

        csp_nonce = getattr(request.state, "csp_nonce", None)
        if csp_nonce:
            safe_nonce = html.escape(csp_nonce, quote=True)
            index_html = index_file.read_text(encoding="utf-8")
            placeholder = '<meta name="csp-nonce" content="" />'
            meta_tag = f'<meta name="csp-nonce" content="{safe_nonce}" />'
            if placeholder in index_html:
                index_html = index_html.replace(placeholder, meta_tag, 1)
            elif "</head>" in index_html:
                index_html = index_html.replace("</head>", f"    {meta_tag}\n  </head>", 1)
            return HTMLResponse(index_html, headers={"Cache-Control": "no-cache"})

        return FileResponse(index_file, headers={"Cache-Control": "no-cache"})

    return app


def _is_within_dir(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


app = create_app()
