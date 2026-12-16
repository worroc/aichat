"""App factory, and how to run the hub as a service."""

import asyncio
import contextlib
import logging
import secrets
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.responses import Response
from starlette.types import Scope

from . import lifecycle, tls
from .api import errors
from .api.deps import TokenBucket
from .api.routes_agents import router as agents_router
from .api.routes_ops import router as ops_router
from .api.routes_reader import router as reader_router
from .config import Settings
from .notify import MemoryNotifier, Notifier
from .service import Services, build_services
from .store import make_store
from .store.base import Store

log = logging.getLogger("aichat")


def _with_operator_key(settings: Settings) -> Settings:
    """Take the key from the env, else from the key file, else generate one for this run."""
    key = settings.operator_key
    path = Path(settings.operator_key_file).expanduser()
    if not key and settings.operator_key_file and path.is_file():
        key = path.read_text().strip()
    if not key:
        key = secrets.token_urlsafe(24)
        log.warning("AICHAT_OPERATOR_KEY not set and %s missing; generated one for this run: %s", path, key)
    return settings.model_copy(update={"operator_key": key})


def create_app(
    settings: Settings | None = None,
    store: Store | None = None,
    notifier: Notifier | None = None,
) -> FastAPI:
    settings = _with_operator_key(settings or Settings())
    if settings.dev:
        log.info("dev mode: operator key file %s, db %s", settings.operator_key_file, settings.db_path)
    store = store or make_store(settings)
    notifier = notifier or MemoryNotifier()
    services = build_services(store, notifier, settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        await store.open()
        await _assign_handles(services)
        sweeper = _start_sweeper(services, settings.blob_sweep_interval)
        try:
            yield
        finally:
            if sweeper is not None:
                sweeper.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await sweeper
            await store.close()

    app = FastAPI(title="aichat", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.services = services
    app.state.rate = TokenBucket(settings.rate_per_sec, settings.rate_burst)
    app.state.join_rate = TokenBucket(settings.join_rate_per_sec, settings.join_rate_burst)

    errors.install(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(agents_router)
    app.include_router(reader_router)
    app.include_router(ops_router)

    @app.get("/health")
    async def health() -> dict:
        return {"ok": True}

    _mount_static(app, settings.static_dir)
    return app


async def _assign_handles(services: Services) -> None:
    """Namespaces made before handles existed get one at hub start."""
    assigned = await services.ops.assign_missing_handles()
    if assigned:
        log.info("gave %d namespace(s) a handle: %s", len(assigned), ", ".join(assigned))


def _start_sweeper(services: Services, interval: float) -> asyncio.Task | None:
    """Expired files are gone for the API at once; this only frees their space, now and then."""
    if interval <= 0:
        return None
    return asyncio.create_task(_sweep_forever(services, interval))


async def _sweep_forever(services: Services, interval: float) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            dropped = await services.blobs.sweep()
        except Exception:
            # The next round tries again; an expired file stays hidden in the meantime.
            log.exception("blob sweep failed")
            continue
        if dropped:
            log.info("dropped the data of %d expired file(s)", dropped)


class UiFiles(StaticFiles):
    """The built UI. ``index.html`` is sent with ``Cache-Control: no-cache``: the browser
    checks it on every load, so a new deploy shows at once. The assets have content hashes
    in their names, so they keep the default caching."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.media_type == "text/html":
            response.headers["Cache-Control"] = "no-cache"
        return response


def _mount_static(app: FastAPI, folder: str) -> None:
    """Serve a built UI (``ui/dist``) at ``/``. Mounted last, so API routes win."""
    if not folder:
        return
    path = Path(folder).expanduser()
    if not (path / "index.html").is_file():
        raise lifecycle.LifecycleError(f"AICHAT_STATIC_DIR {path} has no index.html")
    app.mount("/", UiFiles(directory=path, html=True), name="ui")


GRACEFUL_SHUTDOWN = 5  # seconds open requests (long-polls, SSE) get before they are closed


def serve(settings: Settings) -> None:
    """Run the hub attached to this process (the foreground part of `aichat-server start hub`)."""
    logging.basicConfig(level=logging.INFO)
    _check_tls(settings)
    use_tls = tls.enabled(settings.tls_cert, settings.tls_key)
    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        timeout_graceful_shutdown=GRACEFUL_SHUTDOWN,
        ssl_certfile=str(Path(settings.tls_cert).expanduser()) if use_tls else None,
        ssl_keyfile=str(Path(settings.tls_key).expanduser()) if use_tls else None,
    )


def _check_tls(settings: Settings) -> None:
    try:
        tls.check(settings.tls_cert, settings.tls_key)
    except tls.TlsError as exc:
        raise lifecycle.LifecycleError(str(exc)) from None


def hub_service(settings: Settings) -> lifecycle.Service:
    return lifecycle.Service(
        name="aichat-server",
        host=settings.host,
        port=settings.port,
        pid_file=lifecycle.pid_file(settings.pid_file, settings.port),
        probe_path="/health",
        is_ours=lifecycle.hub_says_ok,
        port_env="AICHAT_PORT",
        relaunch=[sys.executable, "-m", "aichat_server.control", "start", "hub", "--foreground"],
        tls=bool(settings.tls_cert),
        before_start=lambda _log: _check_tls(settings),
    )
