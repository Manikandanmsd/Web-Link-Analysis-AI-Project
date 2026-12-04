"""FastAPI application entrypoint for Website Link Analysis and Prospect Discovery."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from app.config import Settings, get_settings
from app.schemas.link_analysis import LinkAnalysisRequest, LinkAnalysisResponse
from app.schemas.prospect import ProspectDiscoveryRequest, ProspectDiscoveryResponse
from app.services.cache_service import get_cache
from app.services.link_analysis_service import LinkAnalysisService
from app.services.prospect_service import ProspectService
from app.services.website_extractor import (
    InvalidURLError,
    SSRFProtectionError,
    WebsiteFetchError,
)

settings = get_settings()
logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description=(
        "Unified FastAPI backend providing AI-Powered Website Link Analysis "
        "(/link-analysis) and Multi-Platform Prospect Discovery (/prospect-discovery)."
    ),
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_link_analysis_service() -> LinkAnalysisService:
    return LinkAnalysisService(settings=get_settings())


def get_prospect_service() -> ProspectService:
    return ProspectService(settings=get_settings())


@app.exception_handler(HTTPException)
async def http_exception_handler(_: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"success": False, "error": exc.detail},
    )


@app.get("/", include_in_schema=False)
async def demo_dashboard():
    """Serve the interactive interview demo UI."""
    index_path = STATIC_DIR / "index.html"
    if index_path.exists():
        return FileResponse(index_path)
    return {
        "success": True,
        "message": settings.APP_NAME,
        "docs": "/docs",
        "endpoints": ["/link-analysis", "/prospect-discovery", "/health"],
    }


@app.get("/health", tags=["System"])
async def health_check(cfg: Settings = Depends(get_settings)):
    """Return runtime health, active LLM provider, search sources, and cache metrics."""
    cache = get_cache(cfg.CACHE_TTL_SECONDS)
    return {
        "success": True,
        "status": "healthy",
        "app_name": cfg.APP_NAME,
        "version": cfg.APP_VERSION,
        "llm_provider": cfg.active_llm_provider(),
        "search_sources": cfg.configured_search_sources(),
        "cache": cache.stats(),
    }


@app.post(
    "/link-analysis",
    response_model=LinkAnalysisResponse,
    tags=["Website Link Analysis"],
    summary="Analyze a public website URL into 5 structured intelligence sections",
)
async def analyze_link(
    payload: LinkAnalysisRequest,
    service: LinkAnalysisService = Depends(get_link_analysis_service),
) -> LinkAnalysisResponse:
    try:
        return await service.analyze(payload.url)
    except SSRFProtectionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except InvalidURLError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except WebsiteFetchError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Unexpected error during link analysis: {exc}"
        ) from exc


@app.post(
    "/prospect-discovery",
    response_model=ProspectDiscoveryResponse,
    tags=["Prospect Discovery"],
    summary="Discover and consolidate public prospects across multiple platforms",
)
async def discover_prospects(
    payload: ProspectDiscoveryRequest,
    service: ProspectService = Depends(get_prospect_service),
) -> ProspectDiscoveryResponse:
    try:
        return await service.discover(payload.query)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Unexpected error during prospect discovery: {exc}"
        ) from exc


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=settings.APP_HOST,
        port=settings.APP_PORT,
        reload=False,
    )
