"""FastAPI app: read-only JSON endpoints and the built dashboard."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..reports import ReportService

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


def get_reports(request: Request) -> ReportService:
    return request.app.state.reports


Reports = Annotated[ReportService, Depends(get_reports)]


def create_app(container=None, reports: ReportService | None = None) -> FastAPI:
    """Build the app from a Container, or directly from a ReportService (tests)."""
    if reports is None:
        if container is None:
            from ..container import Container

            container = Container()
        reports = ReportService(container.storage, container.engine, container.rules, container.classifier)

    app = FastAPI(
        title="Repository Impact and Health",
        version=__version__,
        description="Reuse evidence, metadata health and language coverage for the SADiLaR repository.",
    )
    app.state.reports = reports

    @app.get("/api/status", tags=["status"])
    def status(r: Reports) -> dict:
        return r.status()

    @app.get("/api/reuse", tags=["reuse"])
    def reuse(r: Reports) -> dict:
        return r.reuse()

    @app.get("/api/reuse/{handle:path}", tags=["reuse"])
    def reuse_for(handle: str, r: Reports) -> dict:
        result = r.reuse_for(handle)
        if result is None:
            raise HTTPException(404, f"No record with handle {handle}")
        return result

    @app.get("/api/metadata-health", tags=["metadata"])
    def metadata_health(r: Reports) -> dict:
        return r.metadata_health()

    @app.get("/api/metadata-health/fix-list.csv", tags=["metadata"], response_class=PlainTextResponse)
    def fix_list(r: Reports) -> PlainTextResponse:
        return PlainTextResponse(
            r.fix_list_csv(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="metadata-fix-list.csv"'},
        )

    @app.get("/api/rules", tags=["metadata"])
    def rules(r: Reports) -> list[dict]:
        return r.rules()

    @app.get("/api/coverage", tags=["coverage"])
    def coverage(r: Reports) -> dict:
        return r.coverage()

    if (STATIC_DIR / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

        @app.get("/", include_in_schema=False)
        def dashboard() -> FileResponse:
            return FileResponse(STATIC_DIR / "index.html")

    return app
