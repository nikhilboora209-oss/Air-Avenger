# Air Avenger-VXVX7S

**Air Avenger** is a GenAI-powered assistant that helps families and communities navigate severe winter smog and urban air pollution. It combines real-time air quality & thermal-inversion forecasting, a physics-based indoor PM2.5 exposure and emissions calculator, and an optimized multi-tool Google Gemini AI architecture.

---

## Key Capabilities

### 1. Live Smog Radar & Safe-Window Forecasting
- Fetches live AQI, `PM2.5`, `PM10`, `NO2`, `O3`, temperature, humidity, and wind speed via Open-Meteo APIs (with regional winter-smog presets as an offline fallback).
- Evaluates **Winter Thermal Inversion Risk** (`Low` -> `Severe`) and explains why cold, calm air traps ground-level pollutants.
- Computes 24-hour hourly curves and highlights **Safe Outdoor / Ventilation Windows** for brief errands or indoor CO₂ flushing.

### 2. Full Gemini GenAI Tool Suite
- **Structured Outputs (`v1beta` JSON Schema)**: Generates strongly-typed, 4-block low-emission daily routines (`Early Morning`, `Midday`, `Evening`, `Night & Sleep`) tailored to household sensitivities, fuels, commute mode, and budget.
- **Function Calling / Agentic Tools**: Streaming AI Coach invokes deterministic Python tools (`get_live_smog_metrics`, `calculate_family_impact`, `lookup_cadr_and_hacks`) to ground answers in real physics and AQI data.
- **Google Search Grounding**: Optional live Search grounding toggle for city-specific winter smog advisories, school alerts, and local clean-air policies.
- **Multimodal Vision IAQ Audit**: Inspects uploaded photos of drafty windows, kitchen stoves/vents, purifier filters, or outdoor haze (`gemini-2.5-pro`) and prescribes low-cost DIY fixes.
- **Morning Audio Briefings**: Spoken morning smog briefings via `gemini-2.5-flash-preview-tts` (with automatic browser Web Speech API fallback).
- **Printable Clean-Air Posters**: Generates family fridge action plans and DIY Corsi-Rosenthal Cube guides via `gemini-2.5-flash-image` (with crisp vector SVG fallback).

### 3. GenAI Optimization & Telemetry
- **Tiered Model Routing**: Routes routine/chat/bulletin tasks to `gemini-2.5-flash` and complex reasoning/vision audits to `gemini-2.5-pro`.
- **Multi-Layer Caching**: 15-minute TTL AQI cache + deterministic `(profile, AQI-band, safe-windows)` hash caching for routines and community bulletins.
- **Live Telemetry (`/api/telemetry`)**: Tracks cache hit rates, estimated tokens saved, model tier distribution, latency, and tool/grounding calls.

### 4. Direct Impact Simulator & Community Action
- **What-If Simulator**: Quantifies personal daily inhaled `PM2.5` reduction (`µg/day`, `%`, and weekly cigarette-equivalent avoided), monthly `CO2e` and `PM2.5` emissions prevented, and net monthly savings.
- **Community Multiplier**: Extrapolates impact across `1` to `500` neighboring households and generates shareable WhatsApp/lobby/email advisories and anti-burning / school-gate no-idling pledges.

---

## Project Structure

```text
.
├── app/
│   ├── __init__.py
│   ├── config.py                # Env settings, model tiers, cache TTL
│   ├── main.py                  # FastAPI app, SSE streaming, static file serving
│   ├── models.py                # Pydantic schemas & structured GenAI payloads
│   ├── services/
│   │   ├── air_quality.py       # Open-Meteo AQI/weather + thermal inversion logic
│   │   ├── cache.py             # Thread-safe TTL cache & AI telemetry
│   │   ├── genai_service.py     # Gemini SDK orchestration (tools, JSON, vision, TTS, image, grounding)
│   │   └── impact_engine.py     # Physics-based PM2.5 dose, CADR sizing & emissions engine
│   └── static/
│       ├── index.html           # Air Avenger SPA UI
│       ├── styles.css           # Atmospheric dark-mode dashboard styles
│       └── app.js               # Interactive charts, simulator, SSE, vision & voice client
├── tests/
│   ├── test_air_quality.py
│   ├── test_api.py
│   └── test_impact_engine.py
├── .env.example
├── .gitignore
├── requirements.txt
└── README.md
```

---

## Quick Start

### 1. Install Dependencies
```bash
python -m pip install -r requirements.txt
```

### 2. Configure Gemini API Key
Copy `.env.example` to `.env` or export `GOOGLE_API_KEY` / `GEMINI_API_KEY`:
```bash
# PowerShell
$env:GOOGLE_API_KEY="your_gemini_api_key_here"
```
*(Without an API key, Air Avenger automatically runs in deterministic physics-engine fallback mode.)*

### 3. Run the Server
```bash
python -m uvicorn app.main:app --reload --port 8000
```
Open `http://127.0.0.1:8000` in your browser.

### 4. Run Tests
```bash
python -m pytest -v
```

---

## API Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Server health, live Gemini availability & configured model tiers |
| `GET` | `/api/air-quality?city=...` | Live/fallback AQI, pollutants, inversion risk & safe windows |
| `GET` | `/api/catalog` | Full catalog of IAQ hacks and sustainable swaps |
| `POST` | `/api/routine-plan` | Structured 4-block low-emission daily routine + CADR target |
| `POST` | `/api/impact-simulate` | Quantitative personal & neighborhood emission/exposure simulation |
| `POST` | `/api/chat/stream` | SSE streaming AI coach (tool calling or Google Search grounding) |
| `POST` | `/api/vision-audit` | Multimodal photo inspection for IAQ & smog infiltration |
| `POST` | `/api/community-bulletin` | Localized WhatsApp / lobby / email community advisories |
| `POST` | `/api/audio-briefing` | Spoken morning smog briefing (`WAV` audio + script) |
| `POST` | `/api/visual-poster` | Printable fridge plan or DIY Corsi-Rosenthal Cube poster |
| `GET` | `/api/telemetry` | Cache hit rate, tokens saved & GenAI routing telemetry |
