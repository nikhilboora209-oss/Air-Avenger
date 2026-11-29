"""Tests for physics-based indoor exposure and emission impact engine."""

from app.models import HouseholdProfile, ImpactSimulationRequest
from app.services.impact_engine import (
    build_deterministic_routine,
    filter_hacks_for_profile,
    filter_swaps_for_profile,
    recommend_cadr_cfm,
    simulate_impact,
)


def test_cadr_recommendation_scales_with_home_area():
    small = HouseholdProfile(home_area_sqft=600)
    large = HouseholdProfile(home_area_sqft=1600)
    assert recommend_cadr_cfm(small) < recommend_cadr_cfm(large)


def test_zero_cost_budget_excludes_paid_hepa_upgrade():
    profile = HouseholdProfile(budget_tier="zero_cost_diy")
    hacks = filter_hacks_for_profile(profile)
    assert all(h.cost_tier != "Upgrade ($80+)" for h in hacks)


def test_wood_heating_prioritizes_clean_heating_swap():
    profile = HouseholdProfile(heating_fuel="wood_coal_biomass")
    swaps = filter_swaps_for_profile(profile)
    assert swaps[0].id == "clean_heating_swap"


def test_routine_has_four_time_blocks():
    profile = HouseholdProfile()
    routine = build_deterministic_routine(profile, ambient_pm25=175.0, safe_windows=["13:00 - 15:00"])
    assert len(routine) == 4
    blocks = [step.time_block for step in routine]
    assert blocks == ["Early Morning", "Midday", "Evening", "Night & Sleep"]


def test_impact_simulation_quantifies_personal_and_community_savings():
    profile = HouseholdProfile(household_size=4, home_type="drafty_older_home", heating_fuel="wood_coal_biomass")
    req = ImpactSimulationRequest(
        profile=profile,
        selected_hack_ids=["corsi_rosenthal_diy", "clean_air_room_sealing", "cooking_spike_control"],
        selected_swap_ids=["clean_heating_swap", "commute_metro_carpool"],
        community_households=40,
        ambient_pm25=200.0,
    )
    res = simulate_impact(req)
    assert res.optimized_daily_inhaled_pm25_ug < res.baseline_daily_inhaled_pm25_ug
    assert res.exposure_reduction_pct > 40.0
    assert res.cigarette_equivalent_avoided_per_week > 1.0
    assert res.monthly_pm25_emissions_avoided_g > 300.0
    assert res.community_monthly_pm25_avoided_kg == round((res.monthly_pm25_emissions_avoided_g * 40) / 1000.0, 2)
