(() => {
  "use strict";

  const byTest = (name) => document.querySelector(`[data-testid="${name}"]`);
  const battleSelect = byTest("battle-select");
  const factionSelect = byTest("faction-select");
  const unitSelect = byTest("unit-select");
  const targetSelect = byTest("target-select");
  const status = byTest("status");
  const compareOutput = byTest("compare-output");

  let battles = [];
  let state = null;

  async function api(path, options = {}) {
    const response = await fetch(path, {
      ...options,
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    });
    let payload;
    try {
      payload = await response.json();
    } catch (_) {
      throw new Error(`non-JSON response from ${path}`);
    }
    if (!response.ok) {
      throw new Error(payload.error || `${response.status} ${response.statusText}`);
    }
    return payload;
  }

  function setStatus(message, error = false) {
    status.textContent = message;
    status.classList.toggle("error", error);
  }

  function replaceOptions(select, values, labeler = (value) => String(value)) {
    select.replaceChildren();
    for (const value of values) {
      const option = document.createElement("option");
      if (typeof value === "object") {
        option.value = value.value;
        option.textContent = value.label;
      } else {
        option.value = value;
        option.textContent = labeler(value);
      }
      select.appendChild(option);
    }
  }

  function currentBattle() {
    return battles.find((item) => item.battle_id === battleSelect.value);
  }

  function renderUnitTable(units) {
    const host = byTest("unit-table");
    const table = document.createElement("table");
    const head = document.createElement("thead");
    head.innerHTML = "<tr><th>Unit</th><th>Side</th><th>Personnel</th><th>Order</th><th>Position</th></tr>";
    table.appendChild(head);
    const body = document.createElement("tbody");
    for (const item of units) {
      const row = document.createElement("tr");
      const values = [
        item.unit_id,
        item.side,
        item.personnel_scenario,
        item.current_order || "—",
        `${Number(item.position_x).toFixed(2)}, ${Number(item.position_y).toFixed(2)}`,
      ];
      for (const value of values) {
        const cell = document.createElement("td");
        cell.textContent = String(value);
        row.appendChild(cell);
      }
      body.appendChild(row);
    }
    table.appendChild(body);
    host.replaceChildren(table);
  }

  function render(nextState) {
    state = nextState;
    byTest("scenario-id").textContent = nextState.scenario_id;
    byTest("step").textContent = `${nextState.current_step} / ${nextState.max_steps}`;
    byTest("command-count").textContent = String(nextState.command_log.length);
    byTest("state-identity").textContent = nextState.state_identity;

    const ownUnits = nextState.units.filter((item) => item.side === nextState.faction);
    const enemyUnits = nextState.units.filter((item) => item.side !== nextState.faction);
    const selectedUnit = unitSelect.value;
    const selectedTarget = targetSelect.value;

    replaceOptions(unitSelect, ownUnits.map((item) => ({ value: item.unit_id, label: item.unit_id })));
    replaceOptions(targetSelect, enemyUnits.map((item) => ({ value: item.unit_id, label: item.unit_id })));
    if ([...unitSelect.options].some((option) => option.value === selectedUnit)) unitSelect.value = selectedUnit;
    if ([...targetSelect.options].some((option) => option.value === selectedTarget)) targetSelect.value = selectedTarget;

    renderUnitTable(nextState.units);
  }

  async function createSession() {
    const battle = currentBattle();
    if (!battle) throw new Error("no battle selected");
    const faction = factionSelect.value;
    if (!faction) throw new Error("no faction selected");
    const nextState = await api("/api/session", {
      method: "POST",
      body: JSON.stringify({ battle_id: battle.battle_id, faction }),
    });
    render(nextState);
    compareOutput.textContent = "No comparison requested.";
    setStatus(`Session ready: ${battle.battle_id} / ${faction}`);
  }

  async function selectBattle() {
    const battle = currentBattle();
    if (!battle) return;
    replaceOptions(factionSelect, battle.factions);
    if (battle.factions.length) factionSelect.value = battle.factions[0];
    await createSession();
  }

  async function issue(action) {
    if (!state) return;
    const body = { unit_id: unitSelect.value, action };
    if (action === "move" || action === "attack") body.target = targetSelect.value;
    setStatus(`Submitting ${action}…`);
    const result = await api("/api/command", { method: "POST", body: JSON.stringify(body) });
    render(result.state);
    setStatus(`${action} accepted`);
  }

  async function advance() {
    setStatus("Advancing authoritative simulation…");
    const nextState = await api("/api/advance", { method: "POST", body: JSON.stringify({ steps: 1 }) });
    render(nextState);
    setStatus(`Advanced to step ${nextState.current_step}`);
  }

  function slot() {
    const value = byTest("save-slot").value.trim();
    if (!value) throw new Error("save slot is required");
    return value;
  }

  async function save() {
    const name = slot();
    await api("/api/save", { method: "POST", body: JSON.stringify({ slot: name }) });
    setStatus(`Saved ${name}`);
  }

  async function resume() {
    const name = slot();
    const nextState = await api("/api/resume", { method: "POST", body: JSON.stringify({ slot: name }) });
    if (battleSelect.value !== nextState.battle_id) battleSelect.value = nextState.battle_id;
    const battle = currentBattle();
    replaceOptions(factionSelect, battle ? battle.factions : nextState.sides);
    factionSelect.value = nextState.faction;
    render(nextState);
    setStatus(`Resumed ${name}`);
  }

  async function compare() {
    const result = await api("/api/compare");
    compareOutput.textContent = JSON.stringify(result, null, 2);
    setStatus("Compared playable state with baseline");
  }

  function guard(fn) {
    return async (event) => {
      if (event) event.preventDefault();
      try {
        await fn(event);
      } catch (error) {
        console.error(error);
        setStatus(error instanceof Error ? error.message : String(error), true);
      }
    };
  }

  battleSelect.addEventListener("change", guard(selectBattle));
  factionSelect.addEventListener("change", guard(createSession));
  for (const button of document.querySelectorAll("[data-action]")) {
    button.addEventListener("click", guard(() => issue(button.dataset.action)));
  }
  byTest("advance").addEventListener("click", guard(advance));
  byTest("save").addEventListener("click", guard(save));
  byTest("resume").addEventListener("click", guard(resume));
  byTest("compare").addEventListener("click", guard(compare));

  guard(async () => {
    const payload = await api("/api/battles");
    battles = payload.battles || [];
    replaceOptions(
      battleSelect,
      battles.map((item) => ({ value: item.battle_id, label: `${item.name} (${item.scenario_id})` })),
    );
    if (!battles.length) throw new Error("no allowlisted battles available");
    battleSelect.value = battles.some((item) => item.battle_id === "guju") ? "guju" : battles[0].battle_id;
    await selectBattle();
  })();
})();
