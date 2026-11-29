"""Optimized multi-tool Gemini GenAI service layer for Air Avenger."""

import asyncio
import base64
import io
import json
import struct
import time
from typing import Any, AsyncGenerator, Optional

from pydantic import BaseModel, Field

from app.config import Settings
from app.models import (
    AirQualityReport,
    CommunityBulletinRequest,
    HouseholdProfile,
    IAQHack,
    ImpactSimulationRequest,
    RoutinePlanResponse,
    RoutineStep,
    SustainableSwap,
)
from app.services.air_quality import AirQualityService
from app.services.cache import OptimizationCache
from app.services.impact_engine import (
    IAQ_HACK_CATALOG,
    SUSTAINABLE_SWAP_CATALOG,
    build_deterministic_routine,
    filter_hacks_for_profile,
    filter_swaps_for_profile,
    recommend_cadr_cfm,
    simulate_impact,
)

try:
    from google import genai
    from google.genai import types

    HAS_GENAI_SDK = True
except ImportError:
    genai = None  # type: ignore[assignment]
    types = None  # type: ignore[assignment]
    HAS_GENAI_SDK = False


COMPACT_SCIENTIFIC_CONTEXT = """
You are Air Avenger, a scientific, empathetic family & community clean-air assistant specializing in severe winter smog and urban air pollution.
Core physics & public-health principles:
1. Thermal inversions trap cold, dense air under warmer air aloft; PM2.5, NO2, and woodsmoke accumulate near ground level during 06:00-10:00 and 18:00-23:30.
2. Indoor air quality (IAQ): Dry sweeping resuspends dust; unvented gas cooking spikes NO2 & ultrafine PM; incense/candles add heavy soot; a sealed 'Clean Air Room' with CADR >= 2/3 room sq ft (or a DIY Corsi-Rosenthal MERV-13 cube) reduces sleeping PM2.5 by 50-75%.
3. Sustainable choices: Cold-start idling emits 3-5x higher PM/CO; wood/biomass fires emit massive local PM2.5; composting prevents carcinogenic PAH smoke from leaf burning; N95/FFP2 masks filter >=94% vs <25% for cloth.
Always tailor advice to the household's location, sensitivities, fuels, commute, and budget, and clearly explain the direct health & emission impact of each choice.
""".strip()


class _LLMRoutinePayload(BaseModel):
    headline: str
    smog_strategy_summary: str
    routine: list[RoutineStep] = Field(min_length=4, max_length=4)


class VisionAuditResult(BaseModel):
    """Structured multimodal room/kitchen/smog audit output."""

    scene_detected: str
    risk_level: str
    key_findings: list[str]
    recommended_hacks: list[str]
    diy_shopping_list: list[str]
    estimated_indoor_pm25_drop_pct: float
    direct_impact_explanation: str
    ai_metadata: dict[str, Any] = Field(default_factory=dict)


def _pcm_to_wav(pcm_bytes: bytes, sample_rate: int = 24000, channels: int = 1, sample_width: int = 2) -> bytes:
    """Wrap raw PCM audio bytes in a standard RIFF WAV container."""
    if pcm_bytes[:4] == b"RIFF":
        return pcm_bytes
    byte_rate = sample_rate * channels * sample_width
    block_align = channels * sample_width
    data_size = len(pcm_bytes)
    buf = io.BytesIO()
    buf.write(b"RIFF")
    buf.write(struct.pack("<I", 36 + data_size))
    buf.write(b"WAVEfmt ")
    buf.write(struct.pack("<IHHIIHH", 16, 1, channels, sample_rate, byte_rate, block_align, sample_width * 8))
    buf.write(b"data")
    buf.write(struct.pack("<I", data_size))
    buf.write(pcm_bytes)
    return buf.getvalue()


class GenAIService:
    """Unified Gemini AI orchestrator with model tiering, caching, tools, vision, TTS, grounding & fallbacks."""

    def __init__(self, settings: Settings, cache: OptimizationCache, aqi_service: AirQualityService) -> None:
        self.settings = settings
        self.cache = cache
        self.aqi_service = aqi_service
        self._client = (
            genai.Client(
                api_key=settings.api_key,
                http_options=types.HttpOptions(api_version="v1beta"),
            )
            if (HAS_GENAI_SDK and settings.has_live_ai and types is not None)
            else None
        )

    @property
    def is_live(self) -> bool:
        return self._client is not None

    def _select_model(self, deep_reasoning: bool = False) -> tuple[str, str]:
        if deep_reasoning:
            return self.settings.pro_model, "pro"
        return self.settings.fast_model, "fast"

    async def generate_routine_plan(
        self, profile: HouseholdProfile, aqi: AirQualityReport, deep_reasoning: bool = False
    ) -> RoutinePlanResponse:
        """Generate structured daily routine, ranked IAQ hacks, and tailored sustainable swaps."""
        t0 = time.perf_counter()
        cache_key = self.cache.make_key(
            "routine_plan",
            {
                "profile": profile.model_dump(),
                "aqi_band": int(aqi.aqi_us // 25),
                "safe_windows": aqi.safe_windows,
                "deep": deep_reasoning,
            },
        )
        cached = self.cache.get(cache_key, estimated_tokens=2400)
        if cached is not None:
            cached.ai_metadata["cached"] = True
            cached.ai_metadata["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
            self.cache.record_ai_event(
                feature="routine_plan",
                model=cached.ai_metadata.get("model", "cache"),
                tier=cached.ai_metadata.get("tier", "fast"),
                latency_ms=cached.ai_metadata["latency_ms"],
                cached=True,
            )
            return cached

        hacks: list[IAQHack] = filter_hacks_for_profile(profile)
        swaps: list[SustainableSwap] = filter_swaps_for_profile(profile)
        cadr = recommend_cadr_cfm(profile)

        # Deterministic baseline simulation
        sim = simulate_impact(
            ImpactSimulationRequest(
                profile=profile,
                selected_hack_ids=[h.id for h in hacks[:3]],
                selected_swap_ids=[s.id for s in swaps[:2]],
                ambient_pm25=aqi.pm25,
            )
        )

        routine = build_deterministic_routine(profile, aqi.pm25, aqi.safe_windows)
        headline = f"{aqi.city} Winter Smog Shield: Cut Family PM2.5 Exposure by ~{sim.exposure_reduction_pct:.0f}%"
        summary = (
            f"Current AQI is {aqi.aqi_us} ({aqi.aqi_category}) with {aqi.inversion_risk} thermal inversion risk. "
            f"Best outdoor/ventilation window: {', '.join(aqi.safe_windows)}."
        )
        model_used = "deterministic-physics-engine"
        tier = "fast"
        used_fallback = True

        if self._client is not None and types is not None:
            model_name, tier = self._select_model(deep_reasoning=deep_reasoning)
            prompt = (
                f"Create a tailored 4-block winter smog daily routine in {profile.language}.\n"
                f"Location: {aqi.city} ({aqi.country}), AQI {aqi.aqi_us} ({aqi.aqi_category}), "
                f"PM2.5={aqi.pm25} ug/m3, NO2={aqi.no2}, Temp={aqi.temperature_c}C, Wind={aqi.wind_kmh} km/h, "
                f"Inversion Risk={aqi.inversion_risk}.\n"
                f"Safe windows: {', '.join(aqi.safe_windows)}.\n"
                f"Household: size={profile.household_size}, sensitivities={profile.sensitivities}, "
                f"home={profile.home_type} ({profile.home_area_sqft} sqft), heating={profile.heating_fuel}, "
                f"cooking={profile.cooking_fuel}, commute={profile.commute_mode} ({profile.daily_commute_km} km/day), "
                f"budget={profile.budget_tier}, has_hepa={profile.has_hepa_purifier}.\n"
                f"Target Clean-Air Room CADR: {cadr} CFM.\n"
                "Return exactly 4 time_block items ('Early Morning', 'Midday', 'Evening', 'Night & Sleep') "
                "with concise, high-impact steps and clear health/emission explanations."
            )
            try:
                resp = await asyncio.to_thread(
                    self._client.models.generate_content,
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=COMPACT_SCIENTIFIC_CONTEXT,
                        response_mime_type="application/json",
                        response_schema=_LLMRoutinePayload,
                        temperature=0.35,
                    ),
                )
                parsed = _LLMRoutinePayload.model_validate_json(resp.text)
                routine = parsed.routine
                headline = parsed.headline
                summary = parsed.smog_strategy_summary
                model_used = model_name
                used_fallback = False
            except Exception:
                used_fallback = True

        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        result = RoutinePlanResponse(
            headline=headline,
            smog_strategy_summary=summary,
            routine=routine,
            iaq_hacks=hacks,
            recommended_swaps=swaps,
            clean_air_room_target_cadr_cfm=cadr,
            total_exposure_reduction_pct=sim.exposure_reduction_pct,
            ai_metadata={
                "model": model_used,
                "tier": tier,
                "structured_output": not used_fallback,
                "cached": False,
                "fallback": used_fallback,
                "latency_ms": latency_ms,
            },
        )
        self.cache.set(cache_key, result)
        self.cache.record_ai_event(
            feature="routine_plan",
            model=model_used,
            tier=tier,
            latency_ms=latency_ms,
            cached=False,
            fallback=used_fallback,
        )
        return result

    def _build_chat_tools(self, profile: HouseholdProfile, aqi: AirQualityReport) -> tuple[list[Any], dict[str, int]]:
        """Create deterministic Python tools for Gemini automatic function calling."""
        tracker = {"calls": 0}

        def get_live_smog_metrics(city_name: str = "") -> dict[str, Any]:
            """Get current PM2.5, AQI, inversion risk, and safe ventilation windows for the city."""
            tracker["calls"] += 1
            return {
                "city": city_name or aqi.city,
                "aqi_us": aqi.aqi_us,
                "category": aqi.aqi_category,
                "pm25_ug_m3": aqi.pm25,
                "no2_ug_m3": aqi.no2,
                "inversion_risk": aqi.inversion_risk,
                "safe_windows": aqi.safe_windows,
                "wind_kmh": aqi.wind_kmh,
                "temperature_c": aqi.temperature_c,
            }

        def calculate_family_impact(
            include_diy_filter: bool = True,
            include_clean_room_sealing: bool = True,
            include_cooking_vent: bool = True,
            include_commute_swap: bool = True,
            community_households: int = 25,
        ) -> dict[str, Any]:
            """Calculate exact daily inhaled PM2.5 reduction and monthly CO2e/PM2.5 emissions saved."""
            tracker["calls"] += 1
            hack_ids = []
            if include_diy_filter:
                hack_ids.append("corsi_rosenthal_diy")
            if include_clean_room_sealing:
                hack_ids.append("clean_air_room_sealing")
            if include_cooking_vent:
                hack_ids.append("cooking_spike_control")
            swap_ids = ["commute_metro_carpool", "induction_electric_prep"] if include_commute_swap else []
            res = simulate_impact(
                ImpactSimulationRequest(
                    profile=profile,
                    selected_hack_ids=hack_ids,
                    selected_swap_ids=swap_ids,
                    community_households=community_households,
                    ambient_pm25=aqi.pm25,
                )
            )
            return res.model_dump()

        def lookup_cadr_and_hacks(budget_preference: str = "") -> dict[str, Any]:
            """Get recommended bedroom purifier CADR (CFM) and top IAQ hacks for the family."""
            tracker["calls"] += 1
            return {
                "recommended_bedroom_cadr_cfm": recommend_cadr_cfm(profile),
                "top_hacks": [
                    {"id": h.id, "title": h.title, "cost": h.cost_tier, "pm25_drop_pct": h.pm25_reduction_pct}
                    for h in IAQ_HACK_CATALOG[:4]
                ],
                "top_swaps": [
                    {"id": s.id, "title": s.title, "monthly_co2e_kg": s.monthly_co2e_saved_kg}
                    for s in SUSTAINABLE_SWAP_CATALOG[:4]
                ],
            }

        return [get_live_smog_metrics, calculate_family_impact, lookup_cadr_and_hacks], tracker

    async def stream_chat(
        self,
        message: str,
        profile: HouseholdProfile,
        aqi: AirQualityReport,
        use_grounding: bool = False,
        deep_reasoning: bool = False,
        history: list[dict[str, str]] | None = None,
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Stream personalized AI coaching with tool-calling or Google Search grounding."""
        t0 = time.perf_counter()
        model_name, tier = self._select_model(deep_reasoning=deep_reasoning)
        history_snippet = "\n".join(
            f"{m.get('role', 'user').upper()}: {m.get('content', '')}" for m in (history or [])[-4:]
        )
        context_block = (
            f"Active City: {aqi.city} | AQI {aqi.aqi_us} ({aqi.aqi_category}) | PM2.5={aqi.pm25} ug/m3 | "
            f"Inversion={aqi.inversion_risk} | Safe windows: {', '.join(aqi.safe_windows)}\n"
            f"Household: {profile.household_size} people, sensitivities={profile.sensitivities}, "
            f"home={profile.home_type} ({profile.home_area_sqft} sqft), heating={profile.heating_fuel}, "
            f"cooking={profile.cooking_fuel}, commute={profile.commute_mode}, language={profile.language}."
        )
        full_prompt = f"{context_block}\n{history_snippet}\nUSER QUESTION: {message}"

        if self._client is not None and types is not None:
            tools_list, tracker = self._build_chat_tools(profile, aqi)
            config_kwargs: dict[str, Any] = {
                "system_instruction": COMPACT_SCIENTIFIC_CONTEXT,
                "temperature": 0.4,
            }
            if use_grounding:
                config_kwargs["tools"] = [types.Tool(google_search=types.GoogleSearch())]
            else:
                config_kwargs["tools"] = tools_list

            try:
                # Use synchronous generate_content in worker thread when function calling is enabled
                # so automatic tool invocation resolves cleanly, then stream chunks to the UI.
                def _run_chat() -> tuple[str, list[str]]:
                    resp = self._client.models.generate_content(
                        model=model_name,
                        contents=full_prompt,
                        config=types.GenerateContentConfig(**config_kwargs),
                    )
                    sources: list[str] = []
                    try:
                        for cand in getattr(resp, "candidates", []) or []:
                            gm = getattr(cand, "grounding_metadata", None)
                            if gm:
                                for chunk in getattr(gm, "grounding_chunks", []) or []:
                                    web = getattr(chunk, "web", None)
                                    if web and getattr(web, "uri", None):
                                        sources.append(f"{getattr(web, 'title', 'Source')}: {web.uri}")
                    except Exception:
                        pass
                    return (resp.text or ""), sources[:5]

                answer_text, grounding_sources = await asyncio.to_thread(_run_chat)
                if answer_text:
                    # Stream in crisp word-group chunks for smooth SSE UX
                    words = answer_text.split(" ")
                    step = 4
                    for i in range(0, len(words), step):
                        piece = " ".join(words[i : i + step])
                        if i + step < len(words):
                            piece += " "
                        yield {"type": "token", "text": piece}
                        await asyncio.sleep(0.012)

                    latency_ms = round((time.perf_counter() - t0) * 1000, 1)
                    self.cache.record_ai_event(
                        feature="chat_coach",
                        model=model_name,
                        tier=tier,
                        latency_ms=latency_ms,
                        tool_calls=tracker["calls"],
                        grounded=use_grounding,
                        fallback=False,
                    )
                    yield {
                        "type": "meta",
                        "model": model_name,
                        "tier": tier,
                        "tool_calls": tracker["calls"],
                        "grounded": use_grounding,
                        "sources": grounding_sources,
                        "latency_ms": latency_ms,
                        "fallback": False,
                    }
                    return
            except Exception:
                pass

        # Deterministic, physics-grounded fallback coach response
        sim = simulate_impact(
            ImpactSimulationRequest(
                profile=profile,
                selected_hack_ids=["corsi_rosenthal_diy", "clean_air_room_sealing", "cooking_spike_control"],
                selected_swap_ids=["commute_metro_carpool", "induction_electric_prep"],
                ambient_pm25=aqi.pm25,
            )
        )
        cadr = recommend_cadr_cfm(profile)
        fallback_reply = (
            f"**{aqi.city} Smog Guidance (AQI {aqi.aqi_us} — {aqi.aqi_category})**\n\n"
            f"Regarding *\"{message.strip()}\"*: Under today's **{aqi.inversion_risk}** thermal inversion "
            f"(PM2.5 ~{aqi.pm25:.0f} ug/m3, wind {aqi.wind_kmh:.1f} km/h), cold air traps pollutants at breathing height.\n\n"
            f"1. **Timing & Ventilation**: Keep windows sealed during morning/evening rush peaks and ventilate briefly for 15-20 mins during **{', '.join(aqi.safe_windows)}**.\n"
            f"2. **Indoor Air Hack**: Set up a Clean Air Bedroom targeting **{cadr} CFM** (a DIY Corsi-Rosenthal MERV-13 cube or HEPA purifier) and run your kitchen exhaust before lighting the stove.\n"
            f"3. **Direct Impact**: Combining these indoor protections with low-emission swaps cuts your household's inhaled PM2.5 by **{sim.exposure_reduction_pct:.1f}%** "
            f"(~{sim.cigarette_equivalent_avoided_per_week:.1f} cigarettes/week avoided per person) and saves **{sim.monthly_co2e_saved_kg:.0f} kg CO2e/month**."
        )
        words = fallback_reply.split(" ")
        for i in range(0, len(words), 5):
            piece = " ".join(words[i : i + 5])
            if i + 5 < len(words):
                piece += " "
            yield {"type": "token", "text": piece}
            await asyncio.sleep(0.01)

        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        self.cache.record_ai_event(
            feature="chat_coach",
            model="deterministic-physics-coach",
            tier="fast",
            latency_ms=latency_ms,
            tool_calls=1,
            grounded=False,
            fallback=True,
        )
        yield {
            "type": "meta",
            "model": "deterministic-physics-coach",
            "tier": "fast",
            "tool_calls": 1,
            "grounded": False,
            "sources": [],
            "latency_ms": latency_ms,
            "fallback": True,
        }

    async def analyze_room_image(
        self, image_bytes: bytes, mime_type: str, note: str, profile: HouseholdProfile, aqi: AirQualityReport
    ) -> VisionAuditResult:
        """Multimodal Gemini Vision inspection for rooms, window gaps, stoves, filters, or outdoor smog."""
        t0 = time.perf_counter()
        if self._client is not None and types is not None:
            prompt = (
                f"Inspect this photo for winter smog & indoor air quality risks in {profile.city} "
                f"(AQI {aqi.aqi_us}, PM2.5={aqi.pm25} ug/m3). Household: {profile.household_size} people, "
                f"sensitivities={profile.sensitivities}, budget={profile.budget_tier}. User note: '{note or 'General IAQ audit'}'.\n"
                "Identify what is shown (window/door frame, kitchen stove, air purifier filter, living room, or outdoor sky), "
                "diagnose pollution infiltration or indoor source risks, list step-by-step DIY fixes with cheap materials, "
                "and explain the direct PM2.5/NO2 impact."
            )
            try:
                resp = await asyncio.to_thread(
                    self._client.models.generate_content,
                    model=self.settings.pro_model,
                    contents=[
                        types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                        prompt,
                    ],
                    config=types.GenerateContentConfig(
                        system_instruction=COMPACT_SCIENTIFIC_CONTEXT,
                        response_mime_type="application/json",
                        response_schema=VisionAuditResult,
                        temperature=0.3,
                    ),
                )
                result = VisionAuditResult.model_validate_json(resp.text)
                latency_ms = round((time.perf_counter() - t0) * 1000, 1)
                result.ai_metadata = {
                    "model": self.settings.pro_model,
                    "tier": "vision",
                    "latency_ms": latency_ms,
                    "fallback": False,
                }
                self.cache.record_ai_event(
                    feature="vision_audit",
                    model=self.settings.pro_model,
                    tier="vision",
                    latency_ms=latency_ms,
                    fallback=False,
                )
                return result
            except Exception:
                pass

        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        self.cache.record_ai_event(
            feature="vision_audit",
            model="iaq-vision-heuristic",
            tier="vision",
            latency_ms=latency_ms,
            fallback=True,
        )
        return VisionAuditResult(
            scene_detected="Indoor Living / Window / Kitchen Zone (Heuristic Audit)",
            risk_level="High" if aqi.aqi_us > 150 else "Moderate",
            key_findings=[
                "Perimeter window/door gaps typically account for 35-55% of winter PM2.5 infiltration during inversion nights.",
                f"With ambient PM2.5 at {aqi.pm25:.0f} ug/m3, unsealed rooms rapidly equilibrate to 60-80% of outdoor haze.",
                "If cooking or dusty floor surfaces are nearby, indoor aerosols stay suspended for hours without active filtration.",
            ],
            recommended_hacks=[
                "Apply V-strip or foam weatherstripping along window sashes and place a weighted draft stopper at the door threshold.",
                f"Position a DIY Corsi-Rosenthal MERV-13 cube ({recommend_cadr_cfm(profile)} CFM target) 1 meter off the wall for unobstructed circulation.",
                "Use damp microfiber wiping on sills and floors instead of dry dusting.",
            ],
            diy_shopping_list=[
                "Closed-cell adhesive foam weatherstrip tape (~$6)",
                "4x MERV-13 pleated filters (20x20x1) + 20-inch box fan (~$35 total)",
                "Microfiber mop pads + spray bottle",
            ],
            estimated_indoor_pm25_drop_pct=52.0,
            direct_impact_explanation=(
                "Sealing visible perimeter drafts slows polluted air exchange (ACH_infiltration), letting a MERV-13 or HEPA unit "
                "scrub indoor PM2.5 below 20 ug/m3 even when outdoor winter smog exceeds 150 ug/m3."
            ),
            ai_metadata={
                "model": "iaq-vision-heuristic",
                "tier": "vision",
                "latency_ms": latency_ms,
                "fallback": True,
            },
        )

    async def generate_community_bulletin(
        self, req: CommunityBulletinRequest, aqi: AirQualityReport
    ) -> dict[str, Any]:
        """Generate a shareable neighborhood/WhatsApp alert or printable pledge."""
        t0 = time.perf_counter()
        cache_key = self.cache.make_key(
            "bulletin",
            {
                "city": aqi.city,
                "aqi_band": int(aqi.aqi_us // 25),
                "focus": req.focus,
                "channel": req.channel,
                "lang": req.profile.language,
            },
        )
        cached = self.cache.get(cache_key, estimated_tokens=800)
        if cached is not None:
            return cached

        focus_titles = {
            "school_run_carpool": "School-Gate No-Idling & Carpool Pact",
            "anti_burning_pledge": "Winter Leaf & Trash Zero-Burning Pledge",
            "elderly_smog_alert": "Neighborhood Severe Smog Health Alert",
            "apartment_clean_air": "Apartment Complex Clean-Air & Safe-Window Guide",
        }
        title = focus_titles[req.focus]
        text = (
            f"*{title} — {req.profile.neighborhood}, {aqi.city}*\n"
            f"Live AQI: {aqi.aqi_us} ({aqi.aqi_category}) | PM2.5: {aqi.pm25:.0f} ug/m3 | Inversion Risk: {aqi.inversion_risk}\n\n"
            f"Safe Window Today: {', '.join(aqi.safe_windows)}\n\n"
            "3 High-Impact Community Actions:\n"
            "1. Zero Cold-Start Idling near school gates & apartment driveways (cuts hyperlocal PM2.5 spikes by 3-5x).\n"
            "2. Compost dry leaves instead of burning — under winter inversions, one yard fire blankets 20+ homes in fine soot.\n"
            "3. Check on elderly neighbors & families with infants; share N95/KF94 masks and keep bedroom doors sealed at night."
        )
        model_used = "deterministic-template"
        fallback = True

        if self._client is not None and types is not None:
            prompt = (
                f"Write a concise, practical, encouraging {req.channel} message in {req.profile.language} for "
                f"{req.profile.neighborhood}, {aqi.city}. Topic: {title}. "
                f"Include today's AQI ({aqi.aqi_us}, {aqi.aqi_category}), PM2.5 ({aqi.pm25} ug/m3), "
                f"Safe Window ({', '.join(aqi.safe_windows)}), and 3 specific community actions with clear quantified impact."
            )
            try:
                resp = await asyncio.to_thread(
                    self._client.models.generate_content,
                    model=self.settings.fast_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=COMPACT_SCIENTIFIC_CONTEXT,
                        temperature=0.4,
                    ),
                )
                if resp.text:
                    text = resp.text.strip()
                    model_used = self.settings.fast_model
                    fallback = False
            except Exception:
                pass

        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        payload = {
            "title": title,
            "channel": req.channel,
            "message": text,
            "ai_metadata": {
                "model": model_used,
                "tier": "fast",
                "latency_ms": latency_ms,
                "fallback": fallback,
            },
        }
        self.cache.set(cache_key, payload)
        self.cache.record_ai_event(
            feature="community_bulletin",
            model=model_used,
            tier="fast",
            latency_ms=latency_ms,
            fallback=fallback,
        )
        return payload

    async def generate_audio_briefing(
        self, profile: HouseholdProfile, aqi: AirQualityReport, text_override: Optional[str] = None
    ) -> dict[str, Any]:
        """Generate a spoken morning smog briefing via Gemini TTS with browser SpeechSynthesis fallback."""
        t0 = time.perf_counter()
        script = text_override or (
            f"Good morning from Air Avenger for {aqi.city}. Today's air quality index is {aqi.aqi_us}, "
            f"which is {aqi.aqi_category}, with fine PM2.5 at {aqi.pm25:.0f} micrograms per cubic meter. "
            f"Inversion risk is {aqi.inversion_risk}. Keep windows closed during morning and evening rush hours, "
            f"and open for a quick 15 minute fresh-air reset during your safest window: {', '.join(aqi.safe_windows)}. "
            f"Run your clean-air bedroom filter at {recommend_cadr_cfm(profile)} CFM overnight, turn on the kitchen exhaust before cooking, "
            "and wear a snug N95 mask outdoors."
        )

        audio_b64: Optional[str] = None
        mime_type = "audio/wav"
        model_used = "browser-speech-synthesis"
        fallback = True

        if self._client is not None and types is not None:
            try:
                def _run_tts() -> Optional[bytes]:
                    resp = self._client.models.generate_content(
                        model=self.settings.tts_model,
                        contents=f"Read this calm, clear family morning air-quality briefing naturally:\n{script}",
                        config=types.GenerateContentConfig(
                            response_modalities=["AUDIO"],
                            speech_config=types.SpeechConfig(
                                voice_config=types.VoiceConfig(
                                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Kore")
                                )
                            ),
                        ),
                    )
                    for cand in getattr(resp, "candidates", []) or []:
                        content = getattr(cand, "content", None)
                        for part in getattr(content, "parts", []) or []:
                            inline = getattr(part, "inline_data", None)
                            if inline and getattr(inline, "data", None):
                                raw = inline.data
                                if isinstance(raw, str):
                                    raw = base64.b64decode(raw)
                                return _pcm_to_wav(raw)
                    return None

                wav_bytes = await asyncio.to_thread(_run_tts)
                if wav_bytes:
                    audio_b64 = base64.b64encode(wav_bytes).decode("ascii")
                    model_used = self.settings.tts_model
                    fallback = False
            except Exception:
                pass

        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        self.cache.record_ai_event(
            feature="audio_briefing",
            model=model_used,
            tier="tts",
            latency_ms=latency_ms,
            fallback=fallback,
        )
        return {
            "script": script,
            "audio_base64": audio_b64,
            "mime_type": mime_type,
            "ai_metadata": {
                "model": model_used,
                "tier": "tts",
                "latency_ms": latency_ms,
                "fallback": fallback,
            },
        }

    async def generate_visual_poster(
        self, profile: HouseholdProfile, aqi: AirQualityReport, theme: str = "family_fridge_plan"
    ) -> dict[str, Any]:
        """Generate a printable visual guide via Gemini Image model or clean dynamic SVG fallback."""
        t0 = time.perf_counter()
        image_b64: Optional[str] = None
        mime_type = "image/svg+xml"
        model_used = "vector-svg-generator"
        fallback = True

        if self._client is not None and types is not None:
            prompt = (
                f"Create a clean, modern, minimalist printable infographic poster titled 'AIR AVENGER: WINTER SMOG ACTION PLAN' "
                f"for {aqi.city} (AQI {aqi.aqi_us}). Show 4 clear illustrated icons: "
                "1) Sealed window & DIY box fan filter, 2) Kitchen exhaust hood on, "
                "3) Metro/carpool & N95 mask, 4) Midday safe-window ventilation. "
                "High-contrast teal, slate, and amber flat vector style, crisp layout."
                if theme == "family_fridge_plan"
                else "Create a clean flat-vector DIY assembly diagram showing how to build a Corsi-Rosenthal Cube air purifier "
                "using four MERV-13 square filters taped into a cube with a 20-inch box fan on top blowing upward, arrows showing clean air flow."
            )
            try:
                def _run_image() -> tuple[Optional[bytes], str]:
                    resp = self._client.models.generate_content(
                        model=self.settings.image_model,
                        contents=prompt,
                        config=types.GenerateContentConfig(response_modalities=["IMAGE", "TEXT"]),
                    )
                    for cand in getattr(resp, "candidates", []) or []:
                        content = getattr(cand, "content", None)
                        for part in getattr(content, "parts", []) or []:
                            inline = getattr(part, "inline_data", None)
                            if inline and getattr(inline, "data", None):
                                raw = inline.data
                                if isinstance(raw, str):
                                    raw = base64.b64decode(raw)
                                return raw, getattr(inline, "mime_type", "image/png") or "image/png"
                    return None, "image/png"

                img_bytes, img_mime = await asyncio.to_thread(_run_image)
                if img_bytes:
                    image_b64 = base64.b64encode(img_bytes).decode("ascii")
                    mime_type = img_mime
                    model_used = self.settings.image_model
                    fallback = False
            except Exception:
                pass

        if image_b64 is None:
            svg = self._render_svg_poster(profile, aqi, theme)
            image_b64 = base64.b64encode(svg.encode("utf-8")).decode("ascii")

        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        self.cache.record_ai_event(
            feature="visual_poster",
            model=model_used,
            tier="image",
            latency_ms=latency_ms,
            fallback=fallback,
        )
        return {
            "theme": theme,
            "image_base64": image_b64,
            "mime_type": mime_type,
            "ai_metadata": {
                "model": model_used,
                "tier": "image",
                "latency_ms": latency_ms,
                "fallback": fallback,
            },
        }

    @staticmethod
    def _render_svg_poster(profile: HouseholdProfile, aqi: AirQualityReport, theme: str) -> str:
        safe_win = ", ".join(aqi.safe_windows[:2])
        cadr = recommend_cadr_cfm(profile)
        title = "WINTER SMOG FRIDGE ACTION PLAN" if theme == "family_fridge_plan" else "DIY CORSI-ROSENTHAL CUBE GUIDE"
        return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 520" width="800" height="520">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#0f172a"/>
      <stop offset="100%" stop-color="#1e293b"/>
    </linearGradient>
  </defs>
  <rect width="800" height="520" rx="20" fill="url(#bg)"/>
  <rect x="28" y="24" width="744" height="84" rx="14" fill="#111827" stroke="#38bdf8" stroke-width="1.5"/>
  <text x="52" y="58" fill="#38bdf8" font-family="Segoe UI, Arial" font-size="14" font-weight="700" letter-spacing="2">AIR AVENGER COMMUNITY GUIDE</text>
  <text x="52" y="88" fill="#f8fafc" font-family="Segoe UI, Arial" font-size="24" font-weight="800">{title}</text>
  <rect x="610" y="38" width="140" height="54" rx="10" fill="{aqi.severity_color}"/>
  <text x="680" y="61" text-anchor="middle" fill="#ffffff" font-family="Segoe UI, Arial" font-size="12" font-weight="700">AQI {aqi.aqi_us}</text>
  <text x="680" y="80" text-anchor="middle" fill="#ffffff" font-family="Segoe UI, Arial" font-size="11">{aqi.city}</text>

  <g font-family="Segoe UI, Arial">
    <rect x="28" y="132" width="360" height="168" rx="14" fill="#1e293b" stroke="#334155"/>
    <text x="48" y="164" fill="#38bdf8" font-size="16" font-weight="700">1. SEAL &amp; FILTER SLEEPING ZONE</text>
    <text x="48" y="192" fill="#cbd5e1" font-size="13">Target CADR: {cadr} CFM (HEPA or MERV-13 Cube)</text>
    <text x="48" y="216" fill="#cbd5e1" font-size="13">Weatherstrip window gaps &amp; door sweeps</text>
    <text x="48" y="240" fill="#94a3b8" font-size="12">Impact: -50% to -70% overnight PM2.5 dose</text>

    <rect x="412" y="132" width="360" height="168" rx="14" fill="#1e293b" stroke="#334155"/>
    <text x="432" y="164" fill="#34d399" font-size="16" font-weight="700">2. SAFE VENTILATION WINDOW</text>
    <text x="432" y="192" fill="#cbd5e1" font-size="13">Best Hours: {safe_win}</text>
    <text x="432" y="216" fill="#cbd5e1" font-size="13">Cross-ventilate 15 mins; seal during peaks</text>
    <text x="432" y="240" fill="#94a3b8" font-size="12">Impact: Flushes CO2 without smog spikes</text>

    <rect x="28" y="320" width="360" height="168" rx="14" fill="#1e293b" stroke="#334155"/>
    <text x="48" y="352" fill="#fbbf24" font-size="16" font-weight="700">3. CLEAN COOKING &amp; DUST CONTROL</text>
    <text x="48" y="380" fill="#cbd5e1" font-size="13">Exhaust fan ON 5 min before stove ignition</text>
    <text x="48" y="404" fill="#cbd5e1" font-size="13">Wet-mop floors; skip incense &amp; candles</text>
    <text x="48" y="428" fill="#94a3b8" font-size="12">Impact: Prevents 250+ ug/m3 indoor spikes</text>

    <rect x="412" y="320" width="360" height="168" rx="14" fill="#1e293b" stroke="#334155"/>
    <text x="432" y="352" fill="#f472b6" font-size="16" font-weight="700">4. LOW-EMISSION COMMUNITY PACT</text>
    <text x="432" y="380" fill="#cbd5e1" font-size="13">Zero car idling; carpool/metro 3x/week</text>
    <text x="432" y="404" fill="#cbd5e1" font-size="13">Compost leaves — never burn yard waste</text>
    <text x="432" y="428" fill="#94a3b8" font-size="12">Impact: Cuts local winter smog at the source</text>
  </g>
</svg>"""
