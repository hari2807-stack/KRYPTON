from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .agent import AgentContext, KryptonAgent
from .config import Settings, load_settings

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    session_id: str | None = None


class SessionRequest(BaseModel):
    title: str = "New session"


class RememberRequest(BaseModel):
    key: str = Field(min_length=1)
    value: str = Field(min_length=1)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    ctx = AgentContext(settings)
    agent = KryptonAgent(ctx)

    app = FastAPI(title="KRYPTON", version=__version__)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.settings = settings
    app.state.ctx = ctx
    app.state.agent = agent

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "llm_configured": settings.llm_configured,
            "search_enabled": settings.search_enabled,
            "tools": [tool.name for tool in ctx.tools.list()],
        }

    @app.get("/api/config")
    def public_config() -> dict[str, Any]:
        return {
            "name": "KRYPTON",
            "version": __version__,
            "mode": "llm" if settings.llm_configured else "local",
            "model": settings.llm_model if settings.llm_configured else "krypton-local-reasoner",
            "search_enabled": settings.search_enabled,
        }

    @app.get("/api/tools")
    def list_tools() -> dict[str, Any]:
        return {
            "tools": [
                {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.parameters,
                }
                for tool in ctx.tools.list()
            ]
        }

    @app.get("/api/sessions")
    def list_sessions() -> dict[str, Any]:
        return {"sessions": ctx.memory.list_sessions()}

    @app.post("/api/sessions")
    def create_session(body: SessionRequest | None = None) -> dict[str, Any]:
        title = body.title if body else "New session"
        return {"session": ctx.memory.create_session(title)}

    @app.get("/api/sessions/{session_id}/messages")
    def session_messages(session_id: str) -> dict[str, Any]:
        session = ctx.memory.get_session(session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
        return {"session": session, "messages": ctx.memory.get_messages(session_id)}

    @app.delete("/api/sessions/{session_id}")
    def delete_session(session_id: str) -> dict[str, Any]:
        deleted = ctx.memory.delete_session(session_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Session not found")
        return {"deleted": session_id}

    @app.get("/api/memory")
    def list_memory() -> dict[str, Any]:
        return {"facts": ctx.memory.search_facts("", limit=100)}

    @app.post("/api/memory")
    def add_memory(body: RememberRequest) -> dict[str, Any]:
        return {"fact": ctx.memory.remember(body.key, body.value)}

    @app.delete("/api/memory/{key}")
    def delete_memory(key: str) -> dict[str, Any]:
        deleted = ctx.memory.delete_fact(key)
        if not deleted:
            raise HTTPException(status_code=404, detail="Fact not found")
        return {"deleted": key}

    @app.post("/api/chat")
    def chat(body: ChatRequest) -> dict[str, Any]:
        message = body.message.strip()
        if not message:
            raise HTTPException(status_code=400, detail="Message is required")
        try:
            return agent.run(body.session_id, message)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    if FRONTEND_DIR.exists():
        app.mount("/assets", StaticFiles(directory=FRONTEND_DIR), name="assets")

        @app.get("/")
        def index() -> FileResponse:
            return FileResponse(
                FRONTEND_DIR / "index.html",
                headers={"Cache-Control": "no-store"},
            )

        @app.get("/favicon.svg")
        def favicon() -> FileResponse:
            return FileResponse(FRONTEND_DIR / "favicon.svg")

        @app.get("/favicon.ico")
        def favicon_ico() -> FileResponse:
            return FileResponse(FRONTEND_DIR / "favicon.svg", media_type="image/svg+xml")

    return app


app = create_app()
