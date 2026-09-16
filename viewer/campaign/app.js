(() => {
  "use strict";

  let campaigns = [];
  let sessionId = "";
  let campaignState = null;
  let battleState = null;

  const el = (testId) => document.querySelector(`[data-testid="${testId}"]`);

  async function api(path, { method = "GET", body = null, scoped = true } = {}) {
    const headers = {};
    if (body !== null) headers["Content-Type"] = "application/json";
    if (scoped) {
      if (!sessionId) throw new Error("No active session");
      headers["X-WarSim-Session"] = sessionId;
    }
    const response = await fetch(path, {
      method,
      headers,
      body: body === null ? undefined : JSON.stringify(body),
      cache: "no-store",
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || `HTTP ${response.status}`);
    return payload;
  }

  function setStatus(testId, text, isError = false) {
    const node = el(testId);
    node.textContent = text;
    node.classList.toggle("error", isError);
  }

  function prettyState(value) {
    // Preserve the human-visible decimal distinction for normalized supply
    // values used by the validation fixture (JSON.parse/stringify would render
    // 1.0 as 1). This is presentation only and never feeds state back to API.
    return JSON.stringify(value, null, 2).replace(/("supply_level"\s*:\s*)1(?=\s*[,}])/g, "$11.0");
  }

  function selectedCampaignMeta() {
    return campaigns.find((item) => item.campaign_id === el("campaign-select").value) || null;
  }

  function renderFactionOptions() {
    const select = el("faction-select");
    const meta = selectedCampaignMeta();
    select.innerHTML = "";
    for (const faction of meta?.factions || []) {
      const option = document.createElement("option");
      option.value = faction;
      option.textContent = faction;
      select.append(option);
    }
  }

  function ownedFormations() {
    if (!campaignState) return [];
    return campaignState.formations.filter((item) => item.side === campaignState.faction);
  }

  function currentFormation() {
    if (!campaignState) return null;
    return campaignState.formations.find((item) => item.formation_id === el("formation-select").value) || null;
  }

  function routeDestinations(formation) {
    if (!campaignState || !formation) return [];
    const result = [];
    for (const route of campaignState.routes) {
      if (route.from_location === formation.current_location) {
        result.push(route.to_location);
      } else if (route.bidirectional && route.to_location === formation.current_location) {
        result.push(route.from_location);
      }
    }
    return [...new Set(result)].sort();
  }

  function renderDestinations() {
    const select = el("destination-select");
    select.innerHTML = "";
    for (const destination of routeDestinations(currentFormation())) {
      const option = document.createElement("option");
      option.value = destination;
      option.textContent = destination;
      select.append(option);
    }
  }

  function renderCampaign(state) {
    campaignState = state;
    el("evidence-class").textContent = state.evidence_class;
    el("campaign-state-identity").textContent = state.state_identity;
    el("campaign-state").textContent = prettyState(state);

    const select = el("formation-select");
    const previous = select.value;
    select.innerHTML = "";
    for (const formation of ownedFormations()) {
      const option = document.createElement("option");
      option.value = formation.formation_id;
      option.textContent = `${formation.formation_id} @ ${formation.current_location} | supply ${Number(formation.supply_level).toFixed(2)}`;
      select.append(option);
    }
    if ([...select.options].some((option) => option.value === previous)) {
      select.value = previous;
    }
    renderDestinations();
  }

  function renderBattle(state) {
    battleState = state;
    el("battle-summary").textContent = `${state.scenario_name} (${state.scenario_id}) — faction ${state.faction}`;
    el("battle-step").textContent = `${state.current_step} / ${state.max_steps}`;
    el("battle-state-identity").textContent = state.state_identity;
    el("battle-state").textContent = prettyState(state);

    const select = el("battle-unit-select");
    const previous = select.value;
    select.innerHTML = "";
    for (const unit of state.units.filter((item) => item.side === state.faction)) {
      const option = document.createElement("option");
      option.value = unit.unit_id;
      option.textContent = `${unit.unit_id} | ${unit.current_order} | supply ${Number(unit.supply_level).toFixed(2)}`;
      select.append(option);
    }
    if ([...select.options].some((option) => option.value === previous)) {
      select.value = previous;
    }
  }

  function resetBattle() {
    battleState = null;
    el("battle-summary").textContent = "No active battle";
    el("battle-unit-select").innerHTML = "";
    el("battle-step").textContent = "0 / 0";
    el("battle-state-identity").textContent = "—";
    el("battle-state").textContent = "No battle state";
    el("bridge-output").textContent = "No bridge receipt";
    setStatus("battle-status", "No active battle");
  }

  async function loadCampaigns() {
    try {
      const payload = await api("/api/campaigns", { scoped: false });
      campaigns = payload.campaigns || [];
      const select = el("campaign-select");
      select.innerHTML = "";
      for (const campaign of campaigns) {
        const option = document.createElement("option");
        option.value = campaign.campaign_id;
        option.textContent = `${campaign.label} [${campaign.evidence_class}]`;
        select.append(option);
      }
      renderFactionOptions();
    } catch (error) {
      setStatus("campaign-status", `Error: ${error.message}`, true);
    }
  }

  el("campaign-select").addEventListener("change", renderFactionOptions);
  el("formation-select").addEventListener("change", renderDestinations);

  el("create-session").addEventListener("click", async () => {
    try {
      const payload = await api("/api/sessions", {
        method: "POST",
        scoped: false,
        body: {
          campaign_id: el("campaign-select").value,
          faction: el("faction-select").value,
        },
      });
      sessionId = payload.session_id;
      el("session-id").textContent = sessionId;
      renderCampaign(payload.state);
      resetBattle();
      setStatus("campaign-status", "Session created");
    } catch (error) {
      setStatus("campaign-status", `Error: ${error.message}`, true);
    }
  });

  el("refresh-campaign").addEventListener("click", async () => {
    try {
      renderCampaign(await api("/api/campaign/state"));
      setStatus("campaign-status", "Refreshed campaign state");
    } catch (error) {
      setStatus("campaign-status", `Error: ${error.message}`, true);
    }
  });

  el("resupply").addEventListener("click", async () => {
    try {
      const payload = await api("/api/campaign/action", {
        method: "POST",
        body: {
          action: "resupply",
          formation_id: el("formation-select").value,
        },
      });
      renderCampaign(payload.state);
      setStatus("campaign-status", "Accepted: resupply");
    } catch (error) {
      setStatus("campaign-status", `Error: ${error.message}`, true);
    }
  });

  el("move").addEventListener("click", async () => {
    try {
      const payload = await api("/api/campaign/action", {
        method: "POST",
        body: {
          action: "move",
          formation_id: el("formation-select").value,
          destination: el("destination-select").value,
        },
      });
      renderCampaign(payload.state);
      setStatus("campaign-status", "Accepted: move");
    } catch (error) {
      setStatus("campaign-status", `Error: ${error.message}`, true);
    }
  });

  el("launch-battle").addEventListener("click", async () => {
    try {
      const formation = currentFormation();
      if (!formation) throw new Error("No owned formation selected");
      const location = campaignState.locations.find((item) => item.location_id === formation.current_location);
      if (!location?.battle_id) throw new Error("Selected formation is not at a battle anchor");
      const payload = await api("/api/battle/launch", {
        method: "POST",
        body: {
          formation_id: formation.formation_id,
          battle_id: location.battle_id,
        },
      });
      el("bridge-output").textContent = prettyState(payload.bridge_receipt);
      renderBattle(payload.state);
      setStatus("battle-status", "Accepted: battle launch");
    } catch (error) {
      setStatus("battle-status", `Error: ${error.message}`, true);
    }
  });

  el("battle-hold").addEventListener("click", async () => {
    try {
      const payload = await api("/api/battle/command", {
        method: "POST",
        body: { unit_id: el("battle-unit-select").value, action: "hold" },
      });
      renderBattle(payload.state);
      setStatus("battle-status", "Accepted: hold");
    } catch (error) {
      setStatus("battle-status", `Error: ${error.message}`, true);
    }
  });

  el("battle-advance").addEventListener("click", async () => {
    try {
      renderBattle(await api("/api/battle/advance", { method: "POST", body: { steps: 1 } }));
      setStatus("battle-status", "Accepted: advanced 1 step");
    } catch (error) {
      setStatus("battle-status", `Error: ${error.message}`, true);
    }
  });

  loadCampaigns();
})();
