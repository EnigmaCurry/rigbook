import json
import logging
import os
import sys
import time
from contextlib import asynccontextmanager
from importlib.metadata import version
from pathlib import Path

import httpx
import uvicorn
from fastapi import Depends, FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles
from packaging.version import Version
from sqlalchemy import delete, select

from sqlalchemy.ext.asyncio import AsyncSession

from rigbook.db import (
    DatabaseLockError,
    DatabaseTooNewError,
    GlobalCache,
    GlobalSetting,
    Setting,
    db_manager,
    get_global_session,
    get_session,
    init_db,
    global_async_session,
)
from rigbook.flrig import router as flrig_router
from rigbook.routes.logbooks import router as logbooks_router
from rigbook.routes.spots import router as spots_router
from rigbook.spots import start_feeds, stop_feeds
from rigbook.routes.adif import router as adif_router
from rigbook.routes.pota import router as pota_router
from rigbook.routes.qrz import router as qrz_router
from rigbook.routes.qrz_sync import router as qrz_sync_router
from rigbook.routes.search import router as search_router
from rigbook.routes.tiles import router as tiles_router
from rigbook.routes.skcc import router as skcc_router
from rigbook.routes.stations import stations_router, tags_router
from rigbook.routes.contacts import router as contacts_router
from rigbook.routes.geo import router as geo_router
from rigbook.routes.notifications import router as notifications_router
from rigbook.sse import (
    router as sse_router,
    start_auto_shutdown,
    stop_auto_shutdown as stop_sse_auto_shutdown,
)
from rigbook.routes.settings import (
    router as settings_router,
    start_auto_backup,
    stop_auto_backup,
)
from rigbook.routes.query import router as query_router
from rigbook.routes.global_settings import router as global_settings_router
from rigbook.routes.solar import router as solar_router
from rigbook.routes.update import router as update_router
from rigbook.routes.achievements import router as achievements_router
from rigbook._build_info import BUILD_GITHUB_ACTIONS, BUILD_ORIGIN_REPO, GIT_SHA

logger = logging.getLogger("rigbook")


def _resource_path(relative: str) -> Path:
    """Resolve path to bundled resource (works in both dev and PyInstaller)."""
    if getattr(sys, "frozen", False):
        base = Path(sys._MEIPASS)
    else:
        base = Path(__file__).parent
    return base / relative


def _handle_shutdown_signal(sig, frame):
    import signal
    import threading
    import time

    from rigbook.sse import notify_shutdown

    notify_shutdown()
    # Restore default handlers so a second signal force-quits
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)

    # Delay the actual shutdown so the event loop can flush SSE to clients
    def deferred_shutdown():
        time.sleep(0.5)
        os.kill(os.getpid(), signal.SIGINT)

    threading.Thread(target=deferred_shutdown, daemon=True).start()


@asynccontextmanager
async def lifespan(app: FastAPI):
    global NO_SHUTDOWN
    import signal

    signal.signal(signal.SIGINT, _handle_shutdown_signal)
    signal.signal(signal.SIGTERM, _handle_shutdown_signal)
    origin = BUILD_ORIGIN_REPO or "local build"
    sha = f" {GIT_SHA}" if GIT_SHA else ""
    logger.info("Rigbook v%s (%s%s)", version("rigbook"), origin, sha)
    if GITHUB_REPO != "EnigmaCurry/rigbook":
        logger.warning("Custom update source: BUILD_ORIGIN_REPO=%s", GITHUB_REPO)
    from rigbook.routes.update import _cleanup_old_binaries

    _cleanup_old_binaries()
    try:
        await init_db()
    except DatabaseTooNewError as e:
        logger.error("%s", e)
        print(f"Error: {e}", file=sys.stderr)
        os.kill(os.getpid(), signal.SIGTERM)
        yield
        return
    # Clear update check cache so we always check once on startup
    async with global_async_session() as gdb:
        await gdb.execute(
            delete(GlobalCache).where(
                GlobalCache.namespace == UPDATE_CACHE_NS,
                GlobalCache.key == UPDATE_CACHE_KEY,
            )
        )
        await gdb.commit()
    if not NO_SHUTDOWN:
        async with global_async_session() as gdb:
            row = (
                await gdb.execute(
                    select(GlobalSetting).where(GlobalSetting.key == "disable_shutdown")
                )
            ).scalar_one_or_none()
            if row and row.value == "true":
                NO_SHUTDOWN = True
    if db_manager.is_open:
        await start_feeds()
        await start_auto_backup()
        if not NO_SHUTDOWN:
            async with global_async_session() as gdb:
                row = (
                    await gdb.execute(
                        select(GlobalSetting).where(
                            GlobalSetting.key == "auto_shutdown_on_disconnect"
                        )
                    )
                ).scalar_one_or_none()
                if row and row.value == "true":
                    await start_auto_shutdown()
    yield
    await stop_sse_auto_shutdown()
    await stop_auto_backup()
    await stop_feeds()
    await db_manager.close()
    await db_manager.close_global()


app = FastAPI(title="Rigbook", version=version("rigbook"), lifespan=lifespan)


@app.middleware("http")
async def http_middleware(request: Request, call_next):
    response: Response = await call_next(request)
    if not request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache"
    if response.status_code >= 400:
        logger.warning(
            '%s - "%s %s" %s',
            request.client.host,
            request.method,
            request.url.path,
            response.status_code,
        )
    return response


NO_SHUTDOWN = os.environ.get("RIGBOOK_NO_SHUTDOWN", "").lower() in ("1", "true", "yes")


@app.get("/api/version")
async def get_version():
    return {
        "version": version("rigbook"),
        "no_shutdown": NO_SHUTDOWN,
        "frozen": getattr(sys, "frozen", False),
    }


GITHUB_REPO = BUILD_ORIGIN_REPO or "EnigmaCurry/rigbook"
UPDATE_CACHE_NS = "update_check"
UPDATE_CACHE_KEY = "latest"
UPDATE_CACHE_TTL = 3600  # 1 hour


@app.get("/api/update-check")
async def check_for_update(
    gdb: AsyncSession = Depends(get_global_session),
    session: AsyncSession = Depends(get_session),
    bust: bool = False,
):
    current = version("rigbook")

    # Only check updates for official GitHub Actions builds
    if not BUILD_GITHUB_ACTIONS:
        return {"current": current, "latest": None, "update_available": False}

    # Check if update checking is disabled (skip when bust=True so settings page can force-check)
    if not bust:
        row = (
            await session.execute(
                select(Setting).where(Setting.key == "update_check_enabled")
            )
        ).scalar_one_or_none()
        if row and row.value == "false":
            return {"current": current, "latest": None, "update_available": False}

    # Bust cache if requested
    if bust:
        await gdb.execute(
            delete(GlobalCache).where(
                GlobalCache.namespace == UPDATE_CACHE_NS,
                GlobalCache.key == UPDATE_CACHE_KEY,
            )
        )
        await gdb.commit()

    # Check cache
    cached = (
        await gdb.execute(
            select(GlobalCache).where(
                GlobalCache.namespace == UPDATE_CACHE_NS,
                GlobalCache.key == UPDATE_CACHE_KEY,
                GlobalCache.expires_at > time.time(),
            )
        )
    ).scalar_one_or_none()

    fresh_fetch = False
    if cached and cached.value:
        data = json.loads(cached.value)
        latest = data["latest"]
        url = data["url"]
        checked_at = data.get("checked_at", time.time())
    else:
        fresh_fetch = True
        # Fetch from GitHub
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.get(
                    f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest",
                    headers={"Accept": "application/vnd.github+json"},
                    timeout=10,
                )
                resp.raise_for_status()
                release = resp.json()
                latest = release["tag_name"].lstrip("v")
                url = release["html_url"]
                logger.info(
                    "Update check (%s): current=%s, latest=%s",
                    GITHUB_REPO,
                    current,
                    latest,
                )
        except Exception:
            logger.info("Update check failed: could not reach GitHub")
            return {"current": current, "latest": None, "update_available": False}

        checked_at = time.time()

        # Store in cache
        await gdb.execute(
            delete(GlobalCache).where(
                GlobalCache.namespace == UPDATE_CACHE_NS,
                GlobalCache.key == UPDATE_CACHE_KEY,
            )
        )
        gdb.add(
            GlobalCache(
                namespace=UPDATE_CACHE_NS,
                key=UPDATE_CACHE_KEY,
                value=json.dumps(
                    {"latest": latest, "url": url, "checked_at": checked_at}
                ),
                expires_at=time.time() + UPDATE_CACHE_TTL,
            )
        )
        await gdb.commit()

    dev_suffixes = ("-dev", "-alpha", "-beta", "-rc")
    is_dev = any(s in current for s in dev_suffixes)
    is_exact = current == latest

    try:
        update_available = not is_dev and Version(latest) > Version(current)
    except Exception:
        update_available = not is_dev and latest != current

    # Check if this version was skipped by the user
    skipped = False
    if update_available:
        row = (
            await session.execute(
                select(Setting).where(Setting.key == "update_skip_version")
            )
        ).scalar_one_or_none()
        if row and row.value == latest:
            skipped = True

    result = {
        "current": current,
        "latest": latest,
        "update_available": update_available,
        "update_skipped": skipped,
        "is_dev": is_dev,
        "is_exact": is_exact,
        "url": url if update_available else None,
        "checked_at": checked_at,
        "next_check_at": checked_at + UPDATE_CACHE_TTL,
    }

    if fresh_fetch:
        from rigbook.sse import broadcast

        broadcast("update-check", result)

    return result


@app.post("/api/update-check/skip")
async def skip_update(
    gdb: AsyncSession = Depends(get_global_session),
    session: AsyncSession = Depends(get_session),
):
    """Skip the currently available update version."""
    # Get the latest known version from meta cache
    cached = (
        await gdb.execute(
            select(GlobalCache).where(
                GlobalCache.namespace == UPDATE_CACHE_NS,
                GlobalCache.key == UPDATE_CACHE_KEY,
            )
        )
    ).scalar_one_or_none()
    if not cached or not cached.value:
        return {"status": "no_update"}
    data = json.loads(cached.value)
    latest = data.get("latest")
    if not latest:
        return {"status": "no_update"}

    # Store the skipped version in logbook settings (will move to meta in Phase 4)
    row = (
        await session.execute(
            select(Setting).where(Setting.key == "update_skip_version")
        )
    ).scalar_one_or_none()
    if row:
        row.value = latest
    else:
        session.add(Setting(key="update_skip_version", value=latest))
    await session.commit()
    logger.info("Skipped update to v%s", latest)
    return {"status": "skipped", "version": latest}


app.include_router(logbooks_router)
app.include_router(contacts_router)
app.include_router(settings_router)
app.include_router(global_settings_router)
app.include_router(flrig_router)
app.include_router(geo_router)
app.include_router(adif_router)
app.include_router(pota_router)
app.include_router(qrz_router)
app.include_router(qrz_sync_router)
app.include_router(search_router)
app.include_router(skcc_router)
app.include_router(stations_router)
app.include_router(tags_router)
app.include_router(tiles_router)
app.include_router(spots_router)
app.include_router(notifications_router)
app.include_router(query_router)
app.include_router(solar_router)
app.include_router(update_router)
app.include_router(achievements_router)
app.include_router(sse_router)

static_dir = _resource_path("static")
if static_dir.is_dir():
    app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")


def _detect_browser_name() -> str:
    import subprocess
    import webbrowser

    name = webbrowser.get().name
    if name == "xdg-open":
        try:
            result = subprocess.run(
                ["xdg-settings", "get", "default-web-browser"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            desktop = result.stdout.strip()
            if desktop:
                return desktop.removesuffix(".desktop")
        except (OSError, subprocess.TimeoutExpired):
            pass
    return name


def _check_running_instance(host: str, port: int, no_browser: bool, pid: int | None = None) -> bool:
    """Check if rigbook is already running at host:port.

    Returns True if we replaced the running instance (caller should continue startup).
    Calls sys.exit() if we should defer to the running instance.
    Returns False if nothing is running.
    """
    import json as _json
    import urllib.request

    url = f"http://{host}:{port}"

    # Quick probe — is anything listening?
    try:
        urllib.request.urlopen(f"{url}/api/version", timeout=2)
    except Exception:
        return False  # nothing running

    # Something is running — gather info
    running_version = None
    running_origin = None
    running_sha = None
    try:
        resp = urllib.request.urlopen(f"{url}/api/version", timeout=2)
        running_version = _json.loads(resp.read()).get("version")
    except Exception:
        pass
    try:
        resp = urllib.request.urlopen(f"{url}/api/update/platform", timeout=2)
        platform_info = _json.loads(resp.read())
        running_origin = platform_info.get("build_origin_repo")
        running_sha = platform_info.get("build_git_sha")
    except Exception:
        pass

    current = version("rigbook")
    my_origin = BUILD_ORIGIN_REPO or None
    my_sha = GIT_SHA or None
    same_lineage = (my_origin == running_origin) or (
        not my_origin and not running_origin
    )

    # Check if we should replace the running instance
    should_replace = False
    if same_lineage and running_version:
        if running_version != current:
            try:
                from packaging.version import Version

                should_replace = Version(current) > Version(running_version)
            except Exception:
                pass
        elif my_sha and running_sha and my_sha != running_sha:
            should_replace = True

    if should_replace and pid:
        import signal

        if running_version == current and my_sha:
            reason = f"v{current} ({running_sha} → {my_sha})"
        else:
            reason = f"v{running_version} → v{current}"
        print(f"Stopping Rigbook {reason} (PID {pid})...")
        try:
            os.kill(pid, signal.SIGTERM)
            for _ in range(20):
                time.sleep(0.5)
                try:
                    os.kill(pid, 0)
                except OSError:
                    break
        except OSError:
            pass
        return True  # replaced — continue startup

    # Not replacing — either open browser or error out
    if not same_lineage:
        import platform as _platform

        running_desc = running_origin or "unknown"
        my_desc = my_origin or "unknown"
        pid_str = str(pid) if pid else "?"
        if _platform.system() == "Windows":
            kill_cmd = f"taskkill /PID {pid_str} /F"
        else:
            kill_cmd = f"kill {pid_str}"
        rv = running_version or "unknown"
        print(
            f"Error: Rigbook v{rv} is already running (PID {pid_str}) "
            f"from build origin {running_desc}.\n"
            f"This binary is v{current} from {my_desc}. "
            f"Stop the other instance first:\n"
            f"  {kill_cmd}",
            file=sys.stderr,
        )
        sys.exit(1)

    if not no_browser:
        import webbrowser

        browser_name = _detect_browser_name()
        rv = running_version or current
        origin = running_origin or "local"
        print(
            f"Rigbook v{rv} ({origin}) is already running — opening {url} in {browser_name}"
        )
        webbrowser.open(url)
    else:
        print(f"Rigbook is already running on {url}")
    sys.exit(0)


def run() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Rigbook - Ham Radio Logbook")
    parser.add_argument(
        "--version",
        action="version",
        version=f"rigbook {version('rigbook')} ({BUILD_ORIGIN_REPO or 'local build'}{' ' + GIT_SHA if GIT_SHA else ''})",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="Enable verbose/debug logging"
    )
    parser.add_argument(
        "name",
        nargs="?",
        default=None,
        help="Logbook name to open (e.g. field-day, default: rigbook)",
    )
    parser.add_argument(
        "--pick",
        action="store_true",
        help="Enable database picker mode",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not open the browser automatically",
    )
    parser.add_argument(
        "--no-shutdown",
        action="store_true",
        help="Disable the shutdown endpoint and auto-shutdown",
    )
    parser.add_argument(
        "-p",
        "--port",
        type=int,
        default=None,
        help="Port to listen on (default: auto-select starting from 8073)",
    )
    args = parser.parse_args()

    global NO_SHUTDOWN
    if args.name and args.name.startswith("__"):
        print("Error: logbook name must not start with '__' (reserved for system databases)")
        sys.exit(1)
    db_manager.configure(db_name=args.name, picker=args.pick)
    if args.no_shutdown:
        NO_SHUTDOWN = True

    import webbrowser

    if not db_manager.picker_mode:
        db_path = db_manager.default_db_path
        if db_path.exists() or not db_manager._db_override:
            try:
                db_manager.check_lock(db_path)
            except DatabaseLockError:
                no_browser = args.no_browser or os.environ.get(
                    "RIGBOOK_NO_BROWSER", ""
                ).lower() in ("1", "true", "yes")
                lock_info = db_manager.read_lock_info(db_path)
                if not lock_info or "host" not in lock_info:
                    lock_info = lock_info or {}
                    lock_info.setdefault(
                        "host", os.environ.get("RIGBOOK_HOST", "127.0.0.1")
                    )
                    lock_info.setdefault(
                        "port", int(os.environ.get("RIGBOOK_PORT", "8073"))
                    )
                _check_running_instance(
                    lock_info["host"],
                    lock_info["port"],
                    no_browser,
                    pid=lock_info.get("pid"),
                )

    log_level = "DEBUG" if args.verbose else "INFO"

    class ColorFormatter(logging.Formatter):
        COLORS = {
            logging.WARNING: "\033[33m",  # orange/yellow
            logging.ERROR: "\033[31m",  # red
            logging.CRITICAL: "\033[31;1m",  # bold red
        }
        RESET = "\033[0m"
        converter = time.gmtime

        def format(self, record):
            msg = super().format(record)
            color = self.COLORS.get(record.levelno)
            if color and sys.stderr.isatty():
                return f"{color}{msg}{self.RESET}"
            return msg

    # Log to file when there's no usable console (Windows windowed build,
    # or macOS .app launched from Finder with no tty).
    _log_to_file = getattr(sys, "frozen", False) and (
        sys.platform == "win32"
        or (sys.platform == "darwin" and not sys.stderr.isatty())
    )
    if _log_to_file:
        from rigbook.db import DB_DIR, migrate_legacy_data_dir

        migrate_legacy_data_dir()
        DB_DIR.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(DB_DIR / "rigbook.log", encoding="utf-8")
        handler.setFormatter(
            logging.Formatter(
                fmt="%(asctime)s UTC %(levelname)s: %(name)s: %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )
    else:
        handler = logging.StreamHandler()
        handler.setFormatter(
            ColorFormatter(
                fmt="%(asctime)s UTC %(levelname)s: %(name)s: %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )
    logging.basicConfig(level=log_level, handlers=[handler])
    logging.getLogger("aiosqlite").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)

    host = os.environ.get("RIGBOOK_HOST", "")
    if not host:
        try:
            import sqlite3 as _sqlite3

            from rigbook.db import META_DB_PATH

            if META_DB_PATH.exists():
                _conn = _sqlite3.connect(str(META_DB_PATH))
                _row = _conn.execute(
                    "SELECT value FROM settings WHERE key = 'default_host'"
                ).fetchone()
                _conn.close()
                if _row and _row[0]:
                    host = _row[0]
        except Exception:
            pass
        if not host:
            host = "127.0.0.1"
    port = args.port or int(os.environ.get("RIGBOOK_PORT", "8073"))

    # Check if rigbook is already running on this port (works in all modes including picker)
    no_browser = args.no_browser or os.environ.get(
        "RIGBOOK_NO_BROWSER", ""
    ).lower() in ("1", "true", "yes")
    _check_running_instance(host, port, no_browser)

    db_manager.set_listen_addr(host, port)

    import threading

    no_browser = args.no_browser or os.environ.get(
        "RIGBOOK_NO_BROWSER", ""
    ).lower() in ("1", "true", "yes")
    if not no_browser:
        default_url = f"http://{host}:{port}"
        env_browser_url = os.environ.get("RIGBOOK_BROWSER_URL", "").strip()

        def open_browser():
            import sqlite3
            import time

            time.sleep(1)
            url = env_browser_url or default_url
            if not env_browser_url:
                try:
                    from rigbook.db import META_DB_PATH

                    if META_DB_PATH.exists():
                        conn = sqlite3.connect(str(META_DB_PATH))
                        rows = conn.execute(
                            "SELECT key, value FROM settings WHERE key IN ('browser_url_override', 'open_browser_on_startup')"
                        ).fetchall()
                        conn.close()
                        settings = dict(rows)
                        if settings.get("open_browser_on_startup") == "false":
                            return
                        if settings.get("browser_url_override"):
                            url = settings["browser_url_override"]
                except Exception:
                    pass
            browser_name = _detect_browser_name()
            logger.info("Opening %s in %s", url, browser_name)
            webbrowser.open(url)

        threading.Thread(target=open_browser, daemon=True).start()

    uvicorn.run(app, host=host, port=port, access_log=False, log_config=None)
