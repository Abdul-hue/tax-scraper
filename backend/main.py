from dotenv import load_dotenv
load_dotenv()
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from app.urls import api_router
import os
import asyncio
import sys
import logging

# Configure logging
def _resolve_log_level(value):
    """LOG_LEVEL -> (level number, rejected value or None).

    A level name in any case ("info", " DEBUG ") is accepted. Anything else
    (a typo, an empty value) used to stop both workers at import; it now gives
    INFO and is reported once as a configuration ERROR (the Q24 rule).
    """
    name = (value if value is not None else "INFO").strip().upper()
    level = logging.getLevelName(name)
    if name and isinstance(level, int):
        return level, None
    return logging.INFO, value


log_level, _rejected_log_level = _resolve_log_level(os.getenv("LOG_LEVEL"))
# RR4: the same line format, plus " request_id=<random id>" at the end of lines
# logged while serving a request, and that request's inputs (names, postcodes,
# credentials ...) masked as *** (app/core/log_privacy.py). Uvicorn's own
# handlers (its error log prints tracebacks) get the same masking.
from app.core import log_privacy
logging.basicConfig(level=log_level, handlers=[log_privacy.build_handler()])
log_privacy.install_on_handlers()
if _rejected_log_level is not None:
    logging.getLogger(__name__).error(
        "Configuration error: LOG_LEVEL=%r is not a logging level; using INFO",
        _rejected_log_level)

# Third-party SDKs/libraries are extremely chatty at DEBUG (full request/response
# dumps, per-hook signing internals, connection-pool churn, etc). Cap them to
# WARNING regardless of our own LOG_LEVEL so app/scraper logs stay readable even
# when LOG_LEVEL=DEBUG is used to debug our own code.
for _noisy_logger in (
    "botocore",
    "boto3",
    "urllib3",
    "s3transfer",
    "asyncio",
):
    logging.getLogger(_noisy_logger).setLevel(logging.WARNING)

# Uvicorn's access log records the full path, query string included. The LR and
# IDU routes accept `username` / `password` query parameters (CAT does not send
# them, but other callers may), and CAT's query strings carry personal data
# (names, date of birth, address, contact details): log the path only.
from app.core.redaction import install_access_log_filter
install_access_log_filter()

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

# Capacity control for scraper jobs (app/core/concurrency.py; performance guide
# 2.10). start() installs the stop-signal hook and opens the shared browser /
# provider slots; shutdown() refuses new work, waits up to
# SCRAPER_SHUTDOWN_GRACE_SECONDS for running jobs, marks the /idu/start sessions
# still pending as "Service restarting" (step 3, Phase 3), then stops the executors.
from contextlib import asynccontextmanager
from app.core import concurrency
from app.scrapers.service import idu_start_shutdown_step


@asynccontextmanager
async def lifespan(_app):
    await concurrency.start()
    try:
        yield
    finally:
        s = concurrency.settings()
        await concurrency.shutdown(s.shutdown_grace_seconds if s is not None else 8.0,
                                   before_executors=idu_start_shutdown_step)


app = FastAPI(title="Scraper API", lifespan=lifespan)

from fastapi.middleware.cors import CORSMiddleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://192.168.80.52:2310",
        "http://192.168.80.52:2510"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# One timing line per API request: route template, status, duration (no query
# string, path values, headers or body). Added last, so it runs outside CORS.
from app.core.request_timing import RequestTimingMiddleware
app.add_middleware(RequestTimingMiddleware)

# Ensure static directory exists for screenshots and PDFs
os.makedirs("static/screenshots", exist_ok=True)
os.makedirs("static/pdfs", exist_ok=True)

# Mount static folder (served at /static/<path>)
app.mount("/static", StaticFiles(directory="static"), name="static")

# Include all API routes
app.include_router(api_router)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
