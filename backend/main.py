from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend import agent, db, seed, tools

load_dotenv()

FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init_db()
    seed.seed_database(force_reset=False)
    yield


app = FastAPI(title="OpsLedger API", version="1.0.0", lifespan=lifespan)

_cors_env = os.getenv("CORS_ORIGINS", "*").strip()
if _cors_env == "*" or not _cors_env:
    _allow_origins = ["*"]
    _allow_credentials = False
else:
    _allow_origins = [o.strip() for o in _cors_env.split(",") if o.strip()]
    _allow_credentials = True

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allow_origins,
    allow_credentials=_allow_credentials,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    thread_id: str
    message: str
    chaos_mode: bool = False


class ApproveRequest(BaseModel):
    thread_id: str
    approved: bool
    chaos_mode: bool = False


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "llm_configured": bool(os.getenv("GEMINI_API_KEY", "").strip()),
        "model": os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
    }


@app.post("/api/chat")
def chat(req: ChatRequest) -> dict[str, Any]:
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty.")
    try:
        return agent.run_chat_turn(
            thread_id=req.thread_id,
            message=req.message.strip(),
            chaos_mode=req.chaos_mode,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Agent error: {exc}") from exc


@app.post("/api/approve")
def approve(req: ApproveRequest) -> dict[str, Any]:
    try:
        return agent.resume_approval(
            thread_id=req.thread_id,
            approved=req.approved,
            chaos_mode=req.chaos_mode,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Approval error: {exc}") from exc


@app.get("/api/orders")
def get_orders() -> dict[str, Any]:
    return {"orders": db.list_orders_with_details()}


@app.get("/api/refunds")
def get_refunds() -> dict[str, Any]:
    return {
        "refunds": db.list_refunds(),
        "audit_logs": db.list_audit_logs(limit=60),
    }


@app.post("/api/reset")
def reset_demo_db() -> dict[str, Any]:
    tools.reset_chaos_counters()
    summary = seed.seed_database(force_reset=True)
    return {"status": "reset", **summary}


if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/")
    def serve_index() -> FileResponse:
        return FileResponse(str(FRONTEND_DIST / "index.html"))

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str) -> FileResponse:
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API route not found")
        candidate = FRONTEND_DIST / full_path
        if candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST / "index.html"))
