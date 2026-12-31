"""The FixFlow API. Run it from the repository root:  python -m backend.api.main"""

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from mcp_servers.complaint.store import ServiceUnavailable

from . import approvals, audit, auth, buildings, complaints, jobs, photos, technicians
from .errors import SafetyNet, add_error_handlers
from .runs import recover, stop_continued_runs


log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app):
    auth.secret()  # stop here if it is missing, not at the first login
    try:
        await recover()
    except ServiceUnavailable:
        log.error("The database cannot be reached. Requests will fail until it is back, "
                  "and unfinished runs continue only after the next start.")
    yield
    await stop_continued_runs()


app = FastAPI(title="FixFlow API", lifespan=lifespan)
add_error_handlers(app)
for part in (approvals, audit, auth, buildings, complaints, jobs, photos, technicians):
    app.include_router(part.router, prefix="/api/v1")
app.add_middleware(SafetyNet)
# Added last, so it is outermost and the browser can also read error answers.
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["*"],
                   allow_headers=["Authorization", "Content-Type"])


if __name__ == "__main__":
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("PORT") or 8080))
