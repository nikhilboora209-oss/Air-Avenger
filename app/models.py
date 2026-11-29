"""Pydantic domain models and structured GenAI output schemas for Air Avenger."""

from typing import Literal, Optional
from pydantic import BaseModel, Field


class HouseholdProfile(BaseModel):
    """Tailored family and home context used to personalize routines and impact math."""

    city: str = Field(default="New Delhi", min_length=1, max_length=120)
    neighborhood: str = Field(default="Residential Sector", max_length=120)
    household_size: int = Field(default=4, ge=1, le=20)
    sensitivities: list[Literal["infants_kids", "seniors", "asthma_copd", "outdoor_workers", "pets"]] = Field(
        default_factory=lambda: ["infants_kids", "seniors"]
    )
    home_type: Literal["apartment", "independent_house", "drafty_older_home"] = "apartment"
    home_area_sqft: int = Field(default=1100, ge=150, le=10000)
    heating_fuel: Literal["electric_heat_pump", "gas_heater", "wood_coal_biomass", "none"] = "gas_heater"
    cooking_fuel: Literal["lpg_natural_gas", "induction_electric", "biomass_kerosene"] = "lpg_natural_gas"
    commute_mode: Literal["petrol_diesel_car", "two_wheeler", "metro_bus", "ev_hybrid", "walk_cycle"] = "petrol_diesel_car"
    daily_commute_km: float = Field(default=18.0, ge=0.0, le=250.0)
    budget_tier: Literal["zero_cost_diy", "budget_friendly", "full_upgrade"] = "budget_friendly"
    has_hepa_purifier: bool = False
    language: str = Field(default="English", max_length=40)


class HourlyAirPoint(BaseModel):
    """Single hourly forecast entry for safe-window calculation."""

    time: str
    hour_label: str
    pm25: float
    pm10: float
    no2: float
    aqi_us: int
    temperature_c: Optional[float] = None
    wind_kmh: Optional[float] = None
    is_safe_window: bool = False


class AirQualityReport(BaseModel):
    """Live or fallback air quality + winter thermal inversion analysis."""

    city: str
    country: str = ""
    latitude: float
    longitude: float
    source: Literal["open_meteo_live", "regional_preset"] = "open_meteo_live"
    updated_at: str
    aqi_us: int
    aqi_category: str
    severity_color: str
    pm25: float
    pm10: float
    no2: float
    o3: float
    temperature_c: float
    humidity_pct: float
    wind_kmh: float
    inversion_risk: Literal["Low", "Moderate", "High", "Severe"]
    inversion_explanation: str
    safe_windows: list[str]
    hourly_forecast: list[HourlyAirPoint]


class RoutineStep(BaseModel):
    """Time-blocked low-emission daily routine action."""

    time_block: Literal["Early Morning", "Midday", "Evening", "Night & Sleep"]
    time_range: str
    title: str
    action_steps: list[str]
    emission_impact: str
    health_why: str
    estimated_pm25_drop_pct: float = Field(ge=0, le=100)


class IAQHack(BaseModel):
    """Actionable indoor air quality intervention."""

    id: str
    title: str
    category: Literal["Filtration", "Ventilation & Sealing", "Source Control", "Cleaning & Habits"]
    cost_tier: Literal["Free / Zero-Cost", "Low-Cost DIY ($5-$40)", "Upgrade ($80+)"]
    impact_score: int = Field(ge=1, le=100)
    pm25_reduction_pct: float = Field(ge=0, le=95)
    how_to: list[str]
    direct_explanation: str


class SustainableSwap(BaseModel):
    """Sustainable lifestyle alternative with direct impact metrics."""

    id: str
    title: str
    category: Literal["Commute", "Cooking", "Heating", "Community & Waste"]
    replaces: str
    daily_pm25_exposure_saved_ug: float
    monthly_pm25_emissions_avoided_g: float
    monthly_co2e_saved_kg: float
    monthly_cost_delta_usd: float
    why_it_matters: str
    community_multiplier_note: str


class RoutinePlanResponse(BaseModel):
    """Structured plan returned by GenAI + deterministic engines."""

    headline: str
    smog_strategy_summary: str
    routine: list[RoutineStep]
    iaq_hacks: list[IAQHack]
    recommended_swaps: list[SustainableSwap]
    clean_air_room_target_cadr_cfm: int
    total_exposure_reduction_pct: float
    ai_metadata: dict


class ImpactSimulationRequest(BaseModel):
    """Input for the 'What If We Switch?' impact calculator."""

    profile: HouseholdProfile
    selected_swap_ids: list[str] = Field(default_factory=list)
    selected_hack_ids: list[str] = Field(default_factory=list)
    community_households: int = Field(default=25, ge=1, le=10000)
    ambient_pm25: Optional[float] = Field(default=None, ge=1.0, le=1000.0)


class ImpactSimulationResponse(BaseModel):
    """Quantitative personal and community impact metrics."""

    baseline_daily_inhaled_pm25_ug: float
    optimized_daily_inhaled_pm25_ug: float
    exposure_reduction_pct: float
    cigarette_equivalent_avoided_per_week: float
    monthly_pm25_emissions_avoided_g: float
    monthly_co2e_saved_kg: float
    monthly_net_savings_usd: float
    community_monthly_pm25_avoided_kg: float
    community_monthly_co2e_saved_tons: float
    impact_narrative: str
    breakdown: list[dict]


class ChatRequest(BaseModel):
    """Conversational assistant request."""

    message: str = Field(..., min_length=1, max_length=4000)
    profile: HouseholdProfile
    use_grounding: bool = False
    deep_reasoning: bool = False
    history: list[dict[str, str]] = Field(default_factory=list)


class CommunityBulletinRequest(BaseModel):
    """Generate shareable community/neighborhood advisory."""

    profile: HouseholdProfile
    focus: Literal["school_run_carpool", "anti_burning_pledge", "elderly_smog_alert", "apartment_clean_air"] = "elderly_smog_alert"
    channel: Literal["whatsapp", "printable_notice", "email"] = "whatsapp"


class AudioBriefingRequest(BaseModel):
    """Request a spoken morning smog briefing."""

    profile: HouseholdProfile
    text_override: Optional[str] = None
