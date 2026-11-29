"""FastAPI application entrypoint and API routes for Air Avenger."""

import json
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.models import (
    AirQualityReport,
    AudioBriefingRequest,
    ChatRequest,
    CommunityBulletinRequest,
    HouseholdProfile,
    ImpactSimulationRequest,
    ImpactSimulationResponse,
    RoutinePlanResponse,
)
from app.services.air_quality import AirQualityService
from app.services.cache import OptimizationCache
from app.services.genai_service import GenAIService
from app.services.impact_engine import (
    IAQ_HACK_CATALOG,
    SUSTAINABLE_SWAP_CATALOG,
    simulate_impact,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app() -> FastAPI:
    settings = get_settings()
    cache = OptimizationCache(default_ttl_seconds=settings.cache_ttl_seconds)
    aqi_service = AirQualityService(cache=cache, timeout_seconds=settings.request_timeout_seconds)
    genai_service = GenAIService(settings=settings, cache=cache, aqi_service=aqi_service)

    app = FastAPI(title=settings.app_name, version=settings.app_version)
    app.state.settings = settings
    app.state.cache = cache
    app.state.aqi_service = aqi_service
    app.state.genai_service = genai_service

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/health")
    async def health() -> dict:
        return {
            "status": "ok",
            "app": settings.app_name,
            "live_gemini_enabled": genai_service.is_live,
            "models": {
                "fast": settings.fast_model,
                "pro": settings.pro_model,
                "vision": settings.pro_model,
                "image": settings.image_model,
                "tts": settings.tts_model,
            },
        }

    @app.get("/api/air-quality", response_model=AirQualityReport)
    async def get_air_quality(city: str = "New Delhi") -> AirQualityReport:
        return await aqi_service.get_air_quality(city)

    @app.get("/api/catalog")
    async def get_catalog() -> dict:
        return {
            "iaq_hacks": [h.model_dump() for h in IAQ_HACK_CATALOG],
            "sustainable_swaps": [s.model_dump() for s in SUSTAINABLE_SWAP_CATALOG],
        }

    @app.post("/api/routine-plan", response_model=RoutinePlanResponse)
    async def generate_routine_plan(
        profile: HouseholdProfile, deep_reasoning: bool = False
    ) -> RoutinePlanResponse:
        aqi = await aqi_service.get_air_quality(profile.city)
        return await genai_service.generate_routine_plan(profile, aqi, deep_reasoning=deep_reasoning)

    @app.post("/api/impact-simulate", response_model=ImpactSimulationResponse)
    async def impact_simulate(req: ImpactSimulationRequest) -> ImpactSimulationResponse:
        if req.ambient_pm25 is None:
            aqi = await aqi_service.get_air_quality(req.profile.city)
            req = req.model_copy(update={"ambient_pm25": aqi.pm25})
        return simulate_impact(req)

    @app.post("/api/chat/stream")
    async def chat_stream(req: ChatRequest) -> StreamingResponse:
        aqi = await aqi_service.get_air_quality(req.profile.city)

        async def event_generator():
            async for chunk in genai_service.stream_chat(
                message=req.message,
                profile=req.profile,
                aqi=aqi,
                use_grounding=req.use_grounding,
                deep_reasoning=req.deep_reasoning,
                history=req.history,
            ):
                yield f"data: {json.dumps(chunk)}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(event_generator(), media_type="text/event-stream")

    @app.post("/api/vision-audit")
    async def vision_audit(
        file: UploadFile = File(...),
        note: str = Form(default=""),
        profile_json: str = Form(default="{}"),
    ) -> dict:
        content = await file.read()
        if not content:
            raise HTTPException(status_code=400, detail="Uploaded image file is empty.")
        if len(content) > 10 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="Image size exceeds 10 MB limit.")

        try:
            profile = HouseholdProfile.model_validate_json(profile_json)
        except Exception:
            profile = HouseholdProfile()

        mime_type = file.content_type or "image/jpeg"
        if not mime_type.startswith("image/"):
            raise HTTPException(status_code=400, detail="Only image uploads are supported.")

        aqi = await aqi_service.get_air_quality(profile.city)
        result = await genai_service.analyze_room_image(content, mime_type, note, profile, aqi)
        return result.model_dump()

    @app.post("/api/community-bulletin")
    async def community_bulletin(req: CommunityBulletinRequest) -> dict:
        aqi = await aqi_service.get_air_quality(req.profile.city)
        return await genai_service.generate_community_bulletin(req, aqi)

    @app.post("/api/audio-briefing")
    async def audio_briefing(req: AudioBriefingRequest) -> dict:
        aqi = await aqi_service.get_air_quality(req.profile.city)
        return await genai_service.generate_audio_briefing(req.profile, aqi, text_override=req.text_override)

    @app.post("/api/visual-poster")
    async def visual_poster(
        profile: HouseholdProfile, theme: str = "family_fridge_plan"
    ) -> dict:
        aqi = await aqi_service.get_air_quality(profile.city)
        return await genai_service.generate_visual_poster(profile, aqi, theme=theme)

    @app.get("/api/telemetry")
    async def telemetry() -> dict:
        return cache.snapshot()

    return app


app = create_app()
