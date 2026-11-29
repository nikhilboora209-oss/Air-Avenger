"""Physics-based indoor exposure, CADR sizing, and emission-reduction engine."""

from app.models import (
    HouseholdProfile,
    IAQHack,
    ImpactSimulationRequest,
    ImpactSimulationResponse,
    RoutineStep,
    SustainableSwap,
)


# Average adult/family-weighted breathing rate ~13.5 m3/day per person
DAILY_INHALATION_M3_PER_PERSON = 13.5
# Berkeley Earth equivalence: ~22 ug/m3 of 24h PM2.5 ~= 1 cigarette (~297 ug inhaled)
UG_PM25_PER_CIGARETTE = 297.0

INFILTRATION_FACTORS = {
    "apartment": 0.58,
    "independent_house": 0.68,
    "drafty_older_home": 0.82,
}

IAQ_HACK_CATALOG: list[IAQHack] = [
    IAQHack(
        id="corsi_rosenthal_diy",
        title="Build a DIY Corsi-Rosenthal Air Filter Cube",
        category="Filtration",
        cost_tier="Low-Cost DIY ($5-$40)",
        impact_score=96,
        pm25_reduction_pct=58.0,
        how_to=[
            "Tape four 20x20 MERV-13 pleated furnace filters into a cube with airflow arrows pointing inward.",
            "Seal a cardboard bottom panel and tape a standard 20-inch box fan facing upward on top.",
            "Run on medium speed in the primary bedroom or living room with doors closed.",
        ],
        direct_explanation="Delivers 350-500 CFM of Clean Air Delivery Rate (CADR) at ~1/4 the cost of commercial HEPA units, capturing >85% of fine PM2.5 per pass.",
    ),
    IAQHack(
        id="clean_air_room_sealing",
        title="Create a Sealed 'Clean Air Sanctuary' Bedroom",
        category="Ventilation & Sealing",
        cost_tier="Free / Zero-Cost",
        impact_score=89,
        pm25_reduction_pct=34.0,
        how_to=[
            "Choose one bedroom for infants, seniors, or asthma-sensitive members.",
            "Place rolled damp towels or adhesive foam weatherstripping along window tracks and under the door gap.",
            "Pre-filter the room 60 minutes before bedtime and keep doors shut overnight.",
        ],
        direct_explanation="Cuts outdoor smog infiltration during nighttime inversion peaks when temperatures drop and outdoor PM2.5 climbs.",
    ),
    IAQHack(
        id="cooking_spike_control",
        title="Eliminate Indoor Cooking PM2.5 & NO2 Spikes",
        category="Source Control",
        cost_tier="Free / Zero-Cost",
        impact_score=87,
        pm25_reduction_pct=28.0,
        how_to=[
            "Always run the exhaust hood (or crack a kitchen window with a box fan blowing OUT) 5 minutes before lighting the stove.",
            "Cook on back burners and keep lids on pots; avoid dry high-heat charring indoors during red-alert smog days.",
            "Use an electric kettle or pressure cooker for water and dal/beans to cut stove burn time by 60%.",
        ],
        direct_explanation="Unvented gas cooking can spike indoor PM2.5 above 250 ug/m3 and NO2 past WHO limits within 15 minutes.",
    ),
    IAQHack(
        id="wet_mop_dust_trap",
        title="Switch from Dry Sweeping to Microfiber Wet-Mopping",
        category="Cleaning & Habits",
        cost_tier="Free / Zero-Cost",
        impact_score=74,
        pm25_reduction_pct=16.0,
        how_to=[
            "Replace dry brooms and feather dusters with a damp microfiber mop and wet cloth wiping.",
            "Leave outdoor shoes at the entrance on a mat so heavy-metal/soot road dust isn't tracked onto carpets.",
            "Pause incense sticks, scented candles, and mosquito coils on high-AQI days.",
        ],
        direct_explanation="Dry sweeping re-suspends settled soot and PM10 back into breathing height for 2-4 hours; wet wiping removes particles permanently.",
    ),
    IAQHack(
        id="smart_ventilation_timing",
        title="Timed Midday Cross-Ventilation (CO2 Reset)",
        category="Ventilation & Sealing",
        cost_tier="Free / Zero-Cost",
        impact_score=78,
        pm25_reduction_pct=18.0,
        how_to=[
            "Keep windows sealed during 06:00-10:30 and 18:30-23:30 inversion peaks.",
            "Open opposite windows for just 15-20 minutes during the afternoon Safe Window when solar warming lifts the inversion layer.",
        ],
        direct_explanation="Flushes stale indoor CO2 and VOC buildup while avoiding peak outdoor PM2.5 intrusion.",
    ),
    IAQHack(
        id="hepa_bedroom_upgrade",
        title="True HEPA H13 Purifier Sized for Bedroom CADR",
        category="Filtration",
        cost_tier="Upgrade ($80+)",
        impact_score=94,
        pm25_reduction_pct=65.0,
        how_to=[
            "Select a unit without ionizers/ozone features and verify CADR >= 2/3 of room area in sq ft.",
            "Vacuum the pre-filter mesh weekly and avoid running on 'Auto' if sensors lag—use steady Medium overnight.",
        ],
        direct_explanation="Achieves 4-5 Air Changes per Hour (ACH), keeping sleeping-zone PM2.5 below WHO 15 ug/m3 guidelines even during 200+ AQI smog.",
    ),
]


SUSTAINABLE_SWAP_CATALOG: list[SustainableSwap] = [
    SustainableSwap(
        id="commute_metro_carpool",
        title="Shift 3+ Trips/Week to Metro, Bus, or Neighborhood Carpool",
        category="Commute",
        replaces="Solo petrol/diesel cold-start driving",
        daily_pm25_exposure_saved_ug=42.0,
        monthly_pm25_emissions_avoided_g=18.5,
        monthly_co2e_saved_kg=54.0,
        monthly_cost_delta_usd=38.0,
        why_it_matters="Cold winter engines run rich fuel mixtures for the first 5-8 minutes, emitting 3-5x more fine particulates, CO, and unburned hydrocarbons than warm engines.",
        community_multiplier_note="If 50 families on one school route carpool 3 days/week, local rush-hour tailpipe PM2.5 drops by ~925 g/month.",
    ),
    SustainableSwap(
        id="induction_electric_prep",
        title="Offload Boiling & Simmering to Induction / Electric Kettle",
        category="Cooking",
        replaces="Open-flame LPG, gas, or kerosene burners",
        daily_pm25_exposure_saved_ug=85.0,
        monthly_pm25_emissions_avoided_g=14.0,
        monthly_co2e_saved_kg=22.0,
        monthly_cost_delta_usd=6.0,
        why_it_matters="Eliminates indoor NO2, ultrafine combustion aerosols, and CO right inside your home where thermal inversions prevent air dilution.",
        community_multiplier_note="Shared electric induction kitchens in 100 apartments cut neighborhood indoor respiratory triggers dramatically.",
    ),
    SustainableSwap(
        id="zero_idling_and_tire_check",
        title="Zero Engine Idling + Correct Winter Tire Pressure",
        category="Commute",
        replaces="10-min morning warm-up idling & underinflated tires",
        daily_pm25_exposure_saved_ug=18.0,
        monthly_pm25_emissions_avoided_g=9.5,
        monthly_co2e_saved_kg=26.0,
        monthly_cost_delta_usd=16.0,
        why_it_matters="Modern fuel-injected cars warm faster driven gently after 30 seconds; idling near school gates creates toxic breathing-height micro-plumes.",
        community_multiplier_note="A school-gate 'No Idling Zone' protects hundreds of children's developing lungs every morning.",
    ),
    SustainableSwap(
        id="clean_heating_swap",
        title="Replace Wood/Coal Heating with Heat Pump or Oil-Filled Radiant Heater",
        category="Heating",
        replaces="Open fireplace, wood stove, or coal brazier",
        daily_pm25_exposure_saved_ug=165.0,
        monthly_pm25_emissions_avoided_g=320.0,
        monthly_co2e_saved_kg=145.0,
        monthly_cost_delta_usd=-12.0,
        why_it_matters="A single residential wood/biomass fire can emit as much PM2.5 in one evening as hundreds of modern cars, pooling directly over neighboring yards.",
        community_multiplier_note="One block shifting away from solid-fuel winter fires is often the fastest way to halve hyperlocal PM2.5 spikes.",
    ),
    SustainableSwap(
        id="compost_not_burn",
        title="Compost Dry Winter Leaves & Mulch Instead of Backyard Burning",
        category="Community & Waste",
        replaces="Open burning of garden leaves or trash",
        daily_pm25_exposure_saved_ug=70.0,
        monthly_pm25_emissions_avoided_g=210.0,
        monthly_co2e_saved_kg=48.0,
        monthly_cost_delta_usd=4.0,
        why_it_matters="Smoldering damp leaf/plastic piles release carcinogenic PAHs, dioxins, and dense PM2.5 that linger at ground level under winter inversions.",
        community_multiplier_note="Organizing one neighborhood leaf-mulching bin prevents smoky evening plumes across 20+ adjacent homes.",
    ),
    SustainableSwap(
        id="n95_commute_and_walk",
        title="N95/FFP2 Seal-Check + Micro-Mobility for Errands < 2 km",
        category="Commute",
        replaces="Short cold-start car trips & cloth masks",
        daily_pm25_exposure_saved_ug=110.0,
        monthly_pm25_emissions_avoided_g=11.0,
        monthly_co2e_saved_kg=29.0,
        monthly_cost_delta_usd=22.0,
        why_it_matters="Properly fitted N95/KF94 respirators filter >=94% of 0.3-2.5 um smog aerosols, while cloth masks block under 25%. Replacing <2 km drives eliminates the dirtiest cold-start phase.",
        community_multiplier_note="Walking/cycling safely during midday clean windows builds neighborhood demand for protected green corridors.",
    ),
]


def recommend_cadr_cfm(profile: HouseholdProfile) -> int:
    """Calculate target Clean Air Delivery Rate (CFM) for a Clean Air bedroom (~25% of home)."""
    bedroom_sqft = max(120, min(400, int(profile.home_area_sqft * 0.25)))
    # AHAM 2/3 rule boosted slightly for severe winter smog (4.8 ACH)
    return int(round(bedroom_sqft * 0.78))


def filter_hacks_for_profile(profile: HouseholdProfile) -> list[IAQHack]:
    """Rank and filter IAQ hacks tailored to budget and home setup."""
    hacks = list(IAQ_HACK_CATALOG)
    if profile.budget_tier == "zero_cost_diy":
        hacks = [h for h in hacks if h.cost_tier != "Upgrade ($80+)"]
    elif profile.has_hepa_purifier:
        # Still keep Corsi-Rosenthal for multi-room coverage, prioritize zero-cost source control
        pass
    return sorted(hacks, key=lambda h: h.impact_score, reverse=True)[:5]


def filter_swaps_for_profile(profile: HouseholdProfile) -> list[SustainableSwap]:
    """Select the highest-leverage sustainable swaps matching the household's actual fuels & commute."""
    scored: list[tuple[int, SustainableSwap]] = []
    for swap in SUSTAINABLE_SWAP_CATALOG:
        score = 50
        if swap.id == "clean_heating_swap":
            score = 100 if profile.heating_fuel == "wood_coal_biomass" else (70 if profile.heating_fuel == "gas_heater" else 20)
        elif swap.id == "induction_electric_prep":
            score = 95 if profile.cooking_fuel != "induction_electric" else 25
        elif swap.id in ("commute_metro_carpool", "zero_idling_and_tire_check", "n95_commute_and_walk"):
            if profile.commute_mode in ("petrol_diesel_car", "two_wheeler"):
                score = 92 if profile.daily_commute_km >= 8 else 78
            else:
                score = 45
        elif swap.id == "compost_not_burn":
            score = 84 if profile.home_type != "apartment" else 65
        scored.append((score, swap))

    scored.sort(key=lambda item: item[0], reverse=True)
    return [item[1] for item in scored[:4]]


def build_deterministic_routine(
    profile: HouseholdProfile, ambient_pm25: float, safe_windows: list[str]
) -> list[RoutineStep]:
    """Create a tailored 4-block low-emission daily routine grounded in hourly inversion dynamics."""
    safe_window_str = safe_windows[0] if safe_windows else "13:00 - 15:00"
    sensitive_note = (
        "Prioritize indoor play & N95/KF94 protection for children/seniors."
        if ("infants_kids" in profile.sensitivities or "seniors" in profile.sensitivities or "asthma_copd" in profile.sensitivities)
        else "Keep strenuous cardio indoors while PM2.5 exceeds 55 ug/m3."
    )
    commute_action = (
        f"Batch errands or take metro/carpool instead of a cold-start drive ({profile.daily_commute_km:.0f} km/day). Set car HVAC to RECIRCULATE in heavy traffic."
        if profile.commute_mode in ("petrol_diesel_car", "two_wheeler")
        else "Wear a well-sealed N95/KF94 mask during outdoor transit segments and avoid walking along arterial roads."
    )

    return [
        RoutineStep(
            time_block="Early Morning",
            time_range="06:30 - 10:00",
            title="Seal Against Morning Inversion & Zero-Idle Commute",
            action_steps=[
                "Keep exterior windows closed during rush-hour thermal inversion trapping.",
                commute_action,
                sensitive_note,
            ],
            emission_impact="Avoids ~600 g CO2e & cold-start PM2.5 spikes by cutting idling/solo trips.",
            health_why=f"Morning PM2.5 (~{ambient_pm25:.0f} ug/m3) pools near ground level before sunlight warms the boundary layer.",
            estimated_pm25_drop_pct=28.0,
        ),
        RoutineStep(
            time_block="Midday",
            time_range=safe_window_str,
            title="Safe-Window CO2 Flush & Electric Meal Prep",
            action_steps=[
                f"Open opposite windows for 15-20 mins during your cleanest window ({safe_window_str}) to flush indoor CO2.",
                "Run wet microfiber mopping instead of dry sweeping to capture settled soot.",
                "Use an electric kettle/pressure cooker or exhaust hood on high while prepping lunch/dinner bases.",
            ],
            emission_impact="Cuts cooking fuel burn by up to 55% and eliminates indoor NO2 buildup.",
            health_why="Midday solar heating raises the mixing height, diluting outdoor smog enough for quick ventilation.",
            estimated_pm25_drop_pct=22.0,
        ),
        RoutineStep(
            time_block="Evening",
            time_range="18:00 - 21:30",
            title="Source-Control Dinner & Community Smoke Prevention",
            action_steps=[
                "Seal windows before sunset when cooling air re-forms the smog lid.",
                "Skip candles, incense, and solid-fuel fires; use electric radiant heat or warm layers.",
                "Check neighborhood chat to discourage leaf/trash burning on calm evenings.",
            ],
            emission_impact="Prevents 10-30 g of evening PM2.5 emissions per household.",
            health_why="Evening traffic + residential heating + cooling air create the steepest 24-hour particulate surge.",
            estimated_pm25_drop_pct=30.0,
        ),
        RoutineStep(
            time_block="Night & Sleep",
            time_range="21:30 - 06:30",
            title="Clean-Air Sanctuary Sleep Recovery",
            action_steps=[
                f"Run your {'HEPA purifier' if profile.has_hepa_purifier else 'DIY Corsi-Rosenthal box'} at {recommend_cadr_cfm(profile)} CFM inside the closed bedroom 60 mins before sleep.",
                "Check door-sweep towels/weatherstripping to minimize hallway smoke seepage.",
                "Run nasal saline rinse before bed if exposed to heavy outdoor haze.",
            ],
            emission_impact="Low-wattage fan filtration (~40-65 W) vs. high-draw resistive space heaters.",
            health_why="8 hours in a low-PM2.5 bedroom cuts total 24-hour inhaled dose by up to 45% for lung recovery.",
            estimated_pm25_drop_pct=45.0,
        ),
    ]


def simulate_impact(req: ImpactSimulationRequest) -> ImpactSimulationResponse:
    """Compute quantitative personal inhaled PM2.5 reduction and community emission savings."""
    ambient = req.ambient_pm25 if req.ambient_pm25 is not None else 140.0
    infiltration = INFILTRATION_FACTORS.get(req.profile.home_type, 0.65)
    # 18 hours indoors + 6 hours ambient/commute exposure weighted
    indoor_base = ambient * infiltration
    if req.profile.cooking_fuel != "induction_electric":
        indoor_base += 14.0
    if req.profile.heating_fuel == "wood_coal_biomass":
        indoor_base += 32.0

    # Weighted 24h average exposure concentration (ug/m3)
    baseline_conc = round((indoor_base * 0.78) + (ambient * 0.22), 1)
    baseline_ug_per_person = round(baseline_conc * DAILY_INHALATION_M3_PER_PERSON, 1)

    hacks_by_id = {h.id: h for h in IAQ_HACK_CATALOG}
    swaps_by_id = {s.id: s for s in SUSTAINABLE_SWAP_CATALOG}

    # Combine filtration/source hacks multiplicatively (diminishing returns, realistic physics)
    remaining_fraction = 1.0
    breakdown: list[dict] = []

    for hack_id in req.selected_hack_ids:
        hack = hacks_by_id.get(hack_id)
        if hack:
            factor = 1.0 - (hack.pm25_reduction_pct / 100.0) * 0.85
            remaining_fraction *= max(0.25, factor)
            breakdown.append(
                {
                    "id": hack.id,
                    "label": hack.title,
                    "type": "IAQ Hack",
                    "exposure_drop_pct": hack.pm25_reduction_pct,
                }
            )

    # Ensure sensible cap at 82% total exposure reduction
    remaining_fraction = max(0.18, remaining_fraction)
    optimized_ug = baseline_ug_per_person * remaining_fraction

    monthly_pm25_g = 0.0
    monthly_co2_kg = 0.0
    monthly_savings_usd = 0.0

    for swap_id in req.selected_swap_ids:
        swap = swaps_by_id.get(swap_id)
        if swap:
            optimized_ug = max(45.0, optimized_ug - swap.daily_pm25_exposure_saved_ug * 0.55)
            monthly_pm25_g += swap.monthly_pm25_emissions_avoided_g
            monthly_co2_kg += swap.monthly_co2e_saved_kg
            monthly_savings_usd += swap.monthly_cost_delta_usd
            breakdown.append(
                {
                    "id": swap.id,
                    "label": swap.title,
                    "type": "Sustainable Swap",
                    "monthly_pm25_g": swap.monthly_pm25_emissions_avoided_g,
                    "monthly_co2e_kg": swap.monthly_co2e_saved_kg,
                }
            )

    optimized_ug = round(optimized_ug, 1)
    reduction_pct = round(max(0.0, ((baseline_ug_per_person - optimized_ug) / baseline_ug_per_person) * 100), 1)
    daily_avoided_ug = max(0.0, baseline_ug_per_person - optimized_ug)
    cigs_avoided_week = round((daily_avoided_ug * 7.0) / UG_PM25_PER_CIGARETTE, 1)

    comm_pm25_kg = round((monthly_pm25_g * req.community_households) / 1000.0, 2)
    comm_co2_tons = round((monthly_co2_kg * req.community_households) / 1000.0, 2)

    narrative = (
        f"At {ambient:.0f} ug/m3 ambient PM2.5, each person in your {req.profile.household_size}-member household "
        f"would inhale ~{baseline_ug_per_person:.0f} ug/day. These actions cut personal exposure by {reduction_pct:.1f}% "
        f"(equivalent to avoiding {cigs_avoided_week:.1f} cigarettes/week per person). "
        f"Across {req.community_households} neighboring homes, the swaps prevent {comm_pm25_kg:.2f} kg of fine soot and "
        f"{comm_co2_tons:.2f} metric tons of CO2e every month."
    )

    return ImpactSimulationResponse(
        baseline_daily_inhaled_pm25_ug=baseline_ug_per_person,
        optimized_daily_inhaled_pm25_ug=optimized_ug,
        exposure_reduction_pct=reduction_pct,
        cigarette_equivalent_avoided_per_week=cigs_avoided_week,
        monthly_pm25_emissions_avoided_g=round(monthly_pm25_g, 1),
        monthly_co2e_saved_kg=round(monthly_co2_kg, 1),
        monthly_net_savings_usd=round(monthly_savings_usd, 1),
        community_monthly_pm25_avoided_kg=comm_pm25_kg,
        community_monthly_co2e_saved_tons=comm_co2_tons,
        impact_narrative=narrative,
        breakdown=breakdown,
    )
