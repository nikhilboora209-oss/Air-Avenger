"""API integration tests for Air Avenger FastAPI application."""

from fastapi.testclient import TestClient

from app.main import create_app


def _make_offline_client(monkeypatch) -> TestClient:
    # Force deterministic mode during automated tests so tests never depend on external APIs/keys
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    from app.config import get_settings

    get_settings.cache_clear()
    app = create_app()

    async def fast_preset(city: str):
        return app.state.aqi_service._build_fallback(city)

    monkeypatch.setattr(app.state.aqi_service, "_fetch_live", fast_preset)
    return TestClient(app)


def test_health_and_catalog(monkeypatch):
    client = _make_offline_client(monkeypatch)
    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["app"] == "Air Avenger"

    r_cat = client.get("/api/catalog")
    assert r_cat.status_code == 200
    cat = r_cat.json()
    assert len(cat["iaq_hacks"]) >= 5
    assert len(cat["sustainable_swaps"]) >= 5


def test_routine_plan_and_cache_hit(monkeypatch):
    client = _make_offline_client(monkeypatch)
    profile = {
        "city": "Lahore",
        "household_size": 5,
        "sensitivities": ["infants_kids"],
        "heating_fuel": "gas_heater",
        "cooking_fuel": "lpg_natural_gas",
        "commute_mode": "petrol_diesel_car",
        "daily_commute_km": 14,
    }
    r1 = client.post("/api/routine-plan", json=profile)
    assert r1.status_code == 200
    d1 = r1.json()
    assert len(d1["routine"]) == 4
    assert d1["ai_metadata"]["cached"] is False

    r2 = client.post("/api/routine-plan", json=profile)
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["ai_metadata"]["cached"] is True

    tel = client.get("/api/telemetry").json()
    assert tel["cache_hits"] >= 1
    assert tel["estimated_tokens_saved"] > 0


def test_impact_simulate_endpoint(monkeypatch):
    client = _make_offline_client(monkeypatch)
    resp = client.post(
        "/api/impact-simulate",
        json={
            "profile": {"city": "New Delhi", "household_size": 4},
            "selected_hack_ids": ["corsi_rosenthal_diy"],
            "selected_swap_ids": ["commute_metro_carpool"],
            "community_households": 25,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["exposure_reduction_pct"] > 0
    assert data["monthly_co2e_saved_kg"] > 0


def test_chat_stream_sse(monkeypatch):
    client = _make_offline_client(monkeypatch)
    resp = client.post(
        "/api/chat/stream",
        json={
            "message": "How do I protect my kids during morning smog?",
            "profile": {"city": "New Delhi", "household_size": 4},
            "use_grounding": False,
        },
    )
    assert resp.status_code == 200
    assert "data:" in resp.text
    assert "[DONE]" in resp.text


def test_vision_audit_bulletin_audio_and_poster(monkeypatch):
    client = _make_offline_client(monkeypatch)

    # Vision audit with synthetic PNG header bytes
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    r_vis = client.post(
        "/api/vision-audit",
        files={"file": ("window.png", png_bytes, "image/png")},
        data={"note": "drafty bedroom window", "profile_json": '{"city": "Krakow"}'},
    )
    assert r_vis.status_code == 200
    assert len(r_vis.json()["recommended_hacks"]) >= 2

    # Community bulletin
    r_bul = client.post(
        "/api/community-bulletin",
        json={"profile": {"city": "Krakow", "neighborhood": "Old Town"}, "focus": "anti_burning_pledge", "channel": "whatsapp"},
    )
    assert r_bul.status_code == 200
    assert "Krakow" in r_bul.json()["message"]

    # Audio briefing
    r_aud = client.post("/api/audio-briefing", json={"profile": {"city": "Krakow"}})
    assert r_aud.status_code == 200
    assert "Krakow" in r_aud.json()["script"]

    # Visual poster
    r_pos = client.post("/api/visual-poster?theme=family_fridge_plan", json={"city": "Krakow"})
    assert r_pos.status_code == 200
    assert len(r_pos.json()["image_base64"]) > 100
