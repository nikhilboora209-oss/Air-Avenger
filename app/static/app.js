// Air Avenger Frontend SPA
const state = {
  aqi: null,
  plan: null,
  catalog: { iaq_hacks: [], sustainable_swaps: [] },
  selectedHackIds: new Set(["corsi_rosenthal_diy", "clean_air_room_sealing", "cooking_spike_control"]),
  selectedSwapIds: new Set(["commute_metro_carpool", "induction_electric_prep"]),
  chatHistory: [],
  profile: {
    city: "New Delhi",
    neighborhood: "Residential Sector",
    household_size: 4,
    sensitivities: ["infants_kids", "seniors"],
    home_type: "apartment",
    home_area_sqft: 1100,
    heating_fuel: "gas_heater",
    cooking_fuel: "lpg_natural_gas",
    commute_mode: "petrol_diesel_car",
    daily_commute_km: 18,
    budget_tier: "budget_friendly",
    has_hepa_purifier: false,
    language: "English",
  },
};

const $ = (id) => document.getElementById(id);

async function apiJson(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    const errText = await res.text();
    throw new Error(errText || `HTTP ${res.status}`);
  }
  return res.json();
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function syncProfileFromForm() {
  const sens = Array.from(document.querySelectorAll('input[name="sens"]:checked')).map((el) => el.value);
  state.profile = {
    city: $("profCity").value.trim() || "New Delhi",
    neighborhood: $("profNeighborhood").value.trim() || "Residential Sector",
    household_size: Number($("profSize").value) || 4,
    sensitivities: sens,
    home_type: $("profHomeType").value,
    home_area_sqft: Number($("profArea").value) || 1100,
    heating_fuel: $("profHeating").value,
    cooking_fuel: $("profCooking").value,
    commute_mode: $("profCommute").value,
    daily_commute_km: Number($("profDistance").value) || 0,
    budget_tier: $("profBudget").value,
    has_hepa_purifier: $("profHepa").checked,
    language: $("profLanguage").value || "English",
  };
  $("cityInput").value = state.profile.city;
}

function setCityUI(city) {
  state.profile.city = city;
  $("cityInput").value = city;
  $("profCity").value = city;
  document.querySelectorAll("#cityChips .chip").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.city.toLowerCase() === city.toLowerCase());
  });
}

async function loadHealth() {
  try {
    const health = await apiJson("/api/health");
    const dot = $("aiStatusDot");
    const text = $("aiStatusText");
    if (health.live_gemini_enabled) {
      dot.classList.remove("fallback");
      text.textContent = "Gemini Live + Telemetry";
    } else {
      dot.classList.add("fallback");
      text.textContent = "Physics Fallback + Telemetry";
    }
  } catch {
    // non-fatal
  }
}

async function loadCatalog() {
  state.catalog = await apiJson("/api/catalog");
  renderSimulatorToggles();
}

async function loadAirQuality(city) {
  const aqi = await apiJson(`/api/air-quality?city=${encodeURIComponent(city)}`);
  state.aqi = aqi;
  renderAirQuality(aqi);
}

function renderAirQuality(aqi) {
  $("cityTitle").textContent = aqi.country ? `${aqi.city}, ${aqi.country}` : aqi.city;
  $("aqiValue").textContent = aqi.aqi_us;
  $("aqiSourceBadge").textContent = aqi.source === "open_meteo_live" ? "Open-Meteo Live" : "Regional Winter Profile";

  const catBadge = $("aqiCategoryBadge");
  catBadge.textContent = aqi.aqi_category;
  catBadge.style.color = aqi.severity_color;
  catBadge.style.background = `${aqi.severity_color}24`;

  const ring = $("aqiRingProgress");
  const circumference = 364.4;
  const pct = Math.min(1, Math.max(0.05, aqi.aqi_us / 400));
  ring.style.strokeDashoffset = String(circumference * (1 - pct));
  ring.style.stroke = aqi.severity_color;

  $("pm25Val").textContent = `${aqi.pm25} µg/m³`;
  $("pm10Val").textContent = `${aqi.pm10} µg/m³`;
  $("no2Val").textContent = `${aqi.no2} µg/m³`;
  $("windVal").textContent = `${aqi.wind_kmh} km/h`;
  $("tempVal").textContent = `${aqi.temperature_c} °C`;
  $("humidityVal").textContent = `${aqi.humidity_pct}%`;

  const invBadge = $("inversionBadge");
  invBadge.textContent = `${aqi.inversion_risk} Inversion Risk`;
  invBadge.className = `badge ${
    aqi.inversion_risk === "Severe" || aqi.inversion_risk === "High" ? "badge-danger" : "badge-warn"
  }`;
  $("inversionExplanation").textContent = aqi.inversion_explanation;

  const winBox = $("safeWindowsList");
  winBox.innerHTML = aqi.safe_windows
    .map((w) => `<span class="safe-pill">${escapeHtml(w)}</span>`)
    .join("");

  const chart = $("hourlyChart");
  const maxPm = Math.max(...aqi.hourly_forecast.map((p) => p.pm25), 35);
  chart.innerHTML = aqi.hourly_forecast
    .map((pt, i) => {
      const h = Math.max(8, Math.round((pt.pm25 / maxPm) * 64));
      const tick = i % 4 === 0 ? pt.hour_label.slice(0, 2) : "";
      return `
        <div class="hour-bar-col" title="${escapeHtml(pt.hour_label)}: ${pt.pm25} µg/m³ (AQI ${pt.aqi_us})">
          <div class="hour-bar ${pt.is_safe_window ? "safe" : ""}" style="height:${h}px"></div>
          <span class="hour-tick">${tick}</span>
        </div>`;
    })
    .join("");
}

async function loadRoutinePlan() {
  const btn = $("regenRoutineBtn");
  btn.disabled = true;
  btn.textContent = "Optimizing...";
  try {
    const deep = $("deepReasoningRoutine").checked;
    const plan = await apiJson(`/api/routine-plan?deep_reasoning=${deep}`, {
      method: "POST",
      body: JSON.stringify(state.profile),
    });
    state.plan = plan;
    renderRoutinePlan(plan);
    renderIaqHacks(plan.iaq_hacks, plan.clean_air_room_target_cadr_cfm);
  } finally {
    btn.disabled = false;
    btn.textContent = "Regenerate Plan";
  }
}

function renderRoutinePlan(plan) {
  $("routineHeadline").textContent = plan.headline;
  $("routineSummary").textContent = plan.smog_strategy_summary;

  const meta = plan.ai_metadata || {};
  $("routineMetaBar").innerHTML = `
    <span class="badge badge-info">Model: ${escapeHtml(meta.model || "engine")}</span>
    <span class="badge badge-success">Tier: ${escapeHtml(meta.tier || "fast")}</span>
    <span class="badge ${meta.cached ? "badge-success" : "badge-warn"}">${meta.cached ? "Cache Hit (Tokens Saved)" : "Fresh Synthesis"}</span>
    <span class="badge badge-info">Latency: ${meta.latency_ms ?? "--"} ms</span>
    <span class="badge badge-success">Est. Exposure Drop: -${plan.total_exposure_reduction_pct}%</span>
  `;

  $("routineGrid").innerHTML = plan.routine
    .map(
      (step) => `
      <div class="card routine-card">
        <div class="card-header-row">
          <span class="badge badge-info">${escapeHtml(step.time_block)} (${escapeHtml(step.time_range)})</span>
          <span class="badge badge-success">-${step.estimated_pm25_drop_pct}% PM2.5</span>
        </div>
        <h4>${escapeHtml(step.title)}</h4>
        <ul>
          ${step.action_steps.map((a) => `<li>${escapeHtml(a)}</li>`).join("")}
        </ul>
        <div class="routine-impact-box">
          <strong>Direct Impact:</strong> ${escapeHtml(step.emission_impact)}<br/>
          <span class="muted-text">${escapeHtml(step.health_why)}</span>
        </div>
      </div>`
    )
    .join("");
}

function renderIaqHacks(hacks, cadr) {
  $("cadrBadge").textContent = `Target Bedroom CADR: ${cadr} CFM`;
  $("iaqHacksList").innerHTML = hacks
    .map(
      (h) => `
      <div class="card hack-card">
        <div class="card-header-row">
          <span class="badge badge-info">${escapeHtml(h.category)}</span>
          <span class="badge badge-success">${escapeHtml(h.cost_tier)} • -${h.pm25_reduction_pct}% PM2.5</span>
        </div>
        <h4>${escapeHtml(h.title)}</h4>
        <ol>${h.how_to.map((step) => `<li>${escapeHtml(step)}</li>`).join("")}</ol>
        <div class="routine-impact-box">
          <strong>Why It Works:</strong> ${escapeHtml(h.direct_explanation)}
        </div>
      </div>`
    )
    .join("");
}

function renderSimulatorToggles() {
  $("simHackToggles").innerHTML = state.catalog.iaq_hacks
    .map(
      (h) => `
      <label class="check-item">
        <input type="checkbox" class="sim-hack-cb" value="${escapeHtml(h.id)}" ${state.selectedHackIds.has(h.id) ? "checked" : ""}/>
        <div>
          <strong>${escapeHtml(h.title)}</strong>
          <div class="muted-text">${escapeHtml(h.cost_tier)} • -${h.pm25_reduction_pct}% indoor PM2.5</div>
        </div>
      </label>`
    )
    .join("");

  $("simSwapToggles").innerHTML = state.catalog.sustainable_swaps
    .map(
      (s) => `
      <label class="check-item">
        <input type="checkbox" class="sim-swap-cb" value="${escapeHtml(s.id)}" ${state.selectedSwapIds.has(s.id) ? "checked" : ""}/>
        <div>
          <strong>${escapeHtml(s.title)}</strong>
          <div class="muted-text">Replaces: ${escapeHtml(s.replaces)} • Saves ${s.monthly_co2e_saved_kg} kg CO₂e/mo</div>
        </div>
      </label>`
    )
    .join("");

  document.querySelectorAll(".sim-hack-cb").forEach((cb) =>
    cb.addEventListener("change", () => {
      cb.checked ? state.selectedHackIds.add(cb.value) : state.selectedHackIds.delete(cb.value);
      runImpactSimulation();
    })
  );
  document.querySelectorAll(".sim-swap-cb").forEach((cb) =>
    cb.addEventListener("change", () => {
      cb.checked ? state.selectedSwapIds.add(cb.value) : state.selectedSwapIds.delete(cb.value);
      runImpactSimulation();
    })
  );
}

async function runImpactSimulation() {
  const communityCount = Number($("communitySlider").value) || 25;
  $("communityCountLabel").textContent = String(communityCount);

  const res = await apiJson("/api/impact-simulate", {
    method: "POST",
    body: JSON.stringify({
      profile: state.profile,
      selected_hack_ids: Array.from(state.selectedHackIds),
      selected_swap_ids: Array.from(state.selectedSwapIds),
      community_households: communityCount,
      ambient_pm25: state.aqi ? state.aqi.pm25 : null,
    }),
  });

  $("kpiExposureDrop").textContent = `-${res.exposure_reduction_pct}%`;
  $("kpiDoseCompare").textContent = `${res.baseline_daily_inhaled_pm25_ug} → ${res.optimized_daily_inhaled_pm25_ug} µg/day`;
  $("kpiCigsAvoided").textContent = `${res.cigarette_equivalent_avoided_per_week}`;
  $("kpiCo2Saved").textContent = `${res.monthly_co2e_saved_kg} kg`;
  $("kpiPmSaved").textContent = `CO₂e/mo & ${res.monthly_pm25_emissions_avoided_g} g PM2.5/mo (Net $${res.monthly_net_savings_usd}/mo)`;
  $("kpiCommunityPm").textContent = `${res.community_monthly_pm25_avoided_kg} kg`;
  $("kpiCommunityCo2").textContent = `PM2.5 & ${res.community_monthly_co2e_saved_tons} t CO₂e/mo prevented`;
  $("impactNarrative").textContent = res.impact_narrative;

  const activeSwaps = state.catalog.sustainable_swaps.filter((s) => state.selectedSwapIds.has(s.id));
  $("swapDetailCards").innerHTML = activeSwaps
    .map(
      (s) => `
      <div class="swap-explain-card">
        <strong>${escapeHtml(s.title)}</strong>
        <p class="muted-text" style="margin:4px 0">${escapeHtml(s.why_it_matters)}</p>
        <div style="color:#34d399;font-size:0.82rem">${escapeHtml(s.community_multiplier_note)}</div>
      </div>`
    )
    .join("");
}

async function sendChatMessage(messageText) {
  const msg = messageText.trim();
  if (!msg) return;

  const container = $("chatMessages");
  const userDiv = document.createElement("div");
  userDiv.className = "chat-msg user";
  userDiv.innerHTML = `<div class="msg-bubble">${escapeHtml(msg)}</div>`;
  container.appendChild(userDiv);

  const botDiv = document.createElement("div");
  botDiv.className = "chat-msg assistant";
  botDiv.innerHTML = `<div class="msg-bubble">Thinking...</div><div class="msg-meta"></div>`;
  container.appendChild(botDiv);
  container.scrollTop = container.scrollHeight;

  const bubble = botDiv.querySelector(".msg-bubble");
  const metaEl = botDiv.querySelector(".msg-meta");
  bubble.textContent = "";

  const res = await fetch("/api/chat/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      message: msg,
      profile: state.profile,
      use_grounding: $("chatGroundingToggle").checked,
      deep_reasoning: $("chatProToggle").checked,
      history: state.chatHistory.slice(-6),
    }),
  });

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let fullReply = "";
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n\n");
    buffer = lines.pop() || "";

    for (const line of lines) {
      if (!line.startsWith("data: ")) continue;
      const raw = line.slice(6).trim();
      if (raw === "[DONE]") continue;
      try {
        const evt = JSON.parse(raw);
        if (evt.type === "token") {
          fullReply += evt.text;
          bubble.textContent = fullReply;
          container.scrollTop = container.scrollHeight;
        } else if (evt.type === "meta") {
          const sourcesHtml = (evt.sources || []).length
            ? ` • Sources: ${evt.sources.map((s) => escapeHtml(s)).join(" | ")}`
            : "";
          metaEl.innerHTML = `${escapeHtml(evt.model)} (${escapeHtml(evt.tier)}) • Tools: ${evt.tool_calls} • ${evt.latency_ms} ms${sourcesHtml}`;
        }
      } catch {
        // ignore partial line
      }
    }
  }

  state.chatHistory.push({ role: "user", content: msg });
  state.chatHistory.push({ role: "assistant", content: fullReply });
}

async function handleVisionSubmit(e) {
  e.preventDefault();
  const fileInput = $("visionFileInput");
  if (!fileInput.files || !fileInput.files[0]) {
    alert("Please choose a photo of a room, window, stove, filter, or outdoor sky first.");
    return;
  }
  const btn = $("visionSubmitBtn");
  btn.disabled = true;
  btn.textContent = "Inspecting with Vision AI...";

  try {
    const formData = new FormData();
    formData.append("file", fileInput.files[0]);
    formData.append("note", $("visionNote").value);
    formData.append("profile_json", JSON.stringify(state.profile));

    const res = await fetch("/api/vision-audit", { method: "POST", body: formData });
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();

    const box = $("visionResultBox");
    box.classList.remove("hidden");
    box.innerHTML = `
      <div class="card-header-row">
        <strong>${escapeHtml(data.scene_detected)}</strong>
        <span class="badge badge-warn">Risk: ${escapeHtml(data.risk_level)} • -${data.estimated_indoor_pm25_drop_pct}% PM2.5</span>
      </div>
      <p><strong>Findings:</strong></p>
      <ul>${data.key_findings.map((f) => `<li>${escapeHtml(f)}</li>`).join("")}</ul>
      <p><strong>Recommended IAQ Hacks:</strong></p>
      <ul>${data.recommended_hacks.map((h) => `<li>${escapeHtml(h)}</li>`).join("")}</ul>
      <p><strong>Low-Cost Materials:</strong> ${data.diy_shopping_list.map((i) => escapeHtml(i)).join(", ")}</p>
      <div class="routine-impact-box">${escapeHtml(data.direct_impact_explanation)}</div>
    `;
  } catch (err) {
    alert(`Vision audit failed: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "Run Vision IAQ Audit";
  }
}

async function handleAudioBriefing() {
  const bar = $("audioPlayerBar");
  const audioEl = $("briefingAudio");
  const preview = $("audioScriptPreview");
  const label = $("audioModelLabel");

  bar.classList.remove("hidden");
  label.textContent = "Generating Morning Smog Briefing...";
  preview.textContent = "";
  audioEl.classList.add("hidden");

  const data = await apiJson("/api/audio-briefing", {
    method: "POST",
    body: JSON.stringify({ profile: state.profile }),
  });

  label.textContent = `Morning Briefing (${data.ai_metadata.model})`;
  preview.textContent = data.script;

  if (data.audio_base64) {
    audioEl.src = `data:${data.mime_type};base64,${data.audio_base64}`;
    audioEl.classList.remove("hidden");
    audioEl.play().catch(() => {});
  } else if ("speechSynthesis" in window) {
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(data.script);
    utter.rate = 0.98;
    window.speechSynthesis.speak(utter);
  }
}

async function openTelemetryModal() {
  const snap = await apiJson("/api/telemetry");
  $("telemetryStats").innerHTML = `
    <div class="card kpi-card"><span class="kpi-label">Cache Hit Rate</span><strong class="kpi-value accent-teal">${snap.cache_hit_rate_pct}%</strong><span class="kpi-sub">${snap.cache_hits} hits / ${snap.total_requests} lookups</span></div>
    <div class="card kpi-card"><span class="kpi-label">Est. Tokens Saved</span><strong class="kpi-value accent-green">${snap.estimated_tokens_saved}</strong><span class="kpi-sub">Via TTL &amp; profile-hash caching</span></div>
    <div class="card kpi-card"><span class="kpi-label">Model Tier Routing</span><strong class="kpi-value accent-sky">${snap.fast_tier_calls}F / ${snap.pro_tier_calls}P</strong><span class="kpi-sub">Vision: ${snap.vision_calls} • TTS: ${snap.tts_calls} • Img: ${snap.image_calls}</span></div>
    <div class="card kpi-card"><span class="kpi-label">Tools &amp; Grounding</span><strong class="kpi-value accent-amber">${snap.tool_calls_executed} / ${snap.grounding_calls}</strong><span class="kpi-sub">Tool calls / Search groundings</span></div>
  `;
  $("telemetryLog").innerHTML = snap.recent_events.length
    ? snap.recent_events
        .map(
          (ev) => `
          <div class="telemetry-row">
            <span><strong>${escapeHtml(ev.feature)}</strong> • ${escapeHtml(ev.model)} (${escapeHtml(ev.tier)})</span>
            <span>${ev.cached ? "CACHE" : "LIVE"} • ${ev.latency_ms} ms</span>
          </div>`
        )
        .join("")
    : `<p class="muted-text">No GenAI events logged yet.</p>`;
  $("telemetryModal").classList.remove("hidden");
}

function bindEvents() {
  // Tabs
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      tab.classList.add("active");
      $(`tab-${tab.dataset.tab}`).classList.add("active");
    });
  });

  // City search & quick chips
  $("citySearchForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const city = $("cityInput").value.trim();
    if (!city) return;
    setCityUI(city);
    await refreshAllForCity();
  });

  document.querySelectorAll("#cityChips .chip").forEach((chip) => {
    chip.addEventListener("click", async () => {
      setCityUI(chip.dataset.city);
      await refreshAllForCity();
    });
  });

  $("regenRoutineBtn").addEventListener("click", loadRoutinePlan);
  $("communitySlider").addEventListener("input", runImpactSimulation);

  // Vision upload preview & submit
  $("visionFileInput").addEventListener("change", (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const img = $("visionPreviewImg");
    img.src = URL.createObjectURL(file);
    img.classList.remove("hidden");
    $("uploadPlaceholder").classList.add("hidden");
  });
  $("visionForm").addEventListener("submit", handleVisionSubmit);

  // Chat form & starter chips
  $("chatForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = $("chatInput");
    const text = input.value;
    input.value = "";
    await sendChatMessage(text);
  });

  document.querySelectorAll("#promptStarters .chip").forEach((btn) => {
    btn.addEventListener("click", () => sendChatMessage(btn.dataset.prompt));
  });

  // Voice input (Web Speech Recognition)
  $("voiceInputBtn").addEventListener("click", () => {
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) {
      alert("Speech recognition is not supported in this browser; please type your question.");
      return;
    }
    const rec = new SpeechRec();
    rec.lang = "en-US";
    rec.onresult = (evt) => {
      $("chatInput").value = evt.results[0][0].transcript;
    };
    rec.start();
  });

  // Community bulletin & Poster
  $("generateBulletinBtn").addEventListener("click", async () => {
    const data = await apiJson("/api/community-bulletin", {
      method: "POST",
      body: JSON.stringify({
        profile: state.profile,
        focus: $("bulletinFocus").value,
        channel: $("bulletinChannel").value,
      }),
    });
    $("bulletinText").textContent = data.message;
    $("bulletinOutputBox").classList.remove("hidden");
  });

  $("copyBulletinBtn").addEventListener("click", () => {
    navigator.clipboard.writeText($("bulletinText").textContent);
    $("copyBulletinBtn").textContent = "Copied!";
    setTimeout(() => ($("copyBulletinBtn").textContent = "Copy Text"), 1500);
  });

  $("generatePosterBtn").addEventListener("click", async () => {
    const btn = $("generatePosterBtn");
    btn.disabled = true;
    btn.textContent = "Generating...";
    try {
      const theme = $("posterTheme").value;
      const data = await apiJson(`/api/visual-poster?theme=${encodeURIComponent(theme)}`, {
        method: "POST",
        body: JSON.stringify(state.profile),
      });
      const src = `data:${data.mime_type};base64,${data.image_base64}`;
      $("posterImg").src = src;
      const dl = $("downloadPosterLink");
      dl.href = src;
      dl.download = data.mime_type.includes("svg") ? `air-avenger-${theme}.svg` : `air-avenger-${theme}.png`;
      $("posterContainer").classList.remove("hidden");
    } finally {
      btn.disabled = false;
      btn.textContent = "Generate Poster";
    }
  });

  // Profile form
  $("profileForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    syncProfileFromForm();
    setCityUI(state.profile.city);
    await refreshAllForCity();
    document.querySelector('.tab[data-tab="routine"]').click();
  });

  // Audio & Telemetry modals
  $("audioBriefingBtn").addEventListener("click", handleAudioBriefing);
  $("stopSpeechBtn").addEventListener("click", () => {
    $("briefingAudio").pause();
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
    $("audioPlayerBar").classList.add("hidden");
  });
  $("telemetryBtn").addEventListener("click", openTelemetryModal);
  $("closeTelemetryBtn").addEventListener("click", () => $("telemetryModal").classList.add("hidden"));
}

async function refreshAllForCity() {
  await loadAirQuality(state.profile.city);
  await Promise.all([loadRoutinePlan(), runImpactSimulation()]);
}

async function init() {
  bindEvents();
  await Promise.all([loadHealth(), loadCatalog()]);
  await refreshAllForCity();
}

init();
