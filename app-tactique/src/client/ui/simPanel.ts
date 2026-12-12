import type { ControlCommand, EmissionKind, FusionParams, ScenarioInfo, SimEmitterState, SimParams, SimRemoteId } from "../../shared/protocol.ts";
import type { Connection } from "../net/connection.ts";
import type { AppState, AppStore } from "../state/appState.ts";
import { updateSettings } from "../state/appState.ts";
import { button, fieldset, select, slider, toggle, type Slider } from "./controls.ts";
import { h, setText } from "./dom.ts";
import { formatClock, formatDistance } from "./format.ts";
import { apiFetch } from "../state/token.ts";
import type { SimEditor, Tool } from "./simEditor.ts";

const FALLBACK_SCENARIOS: ScenarioInfo[] = [
  { id: "traversee", title: "Traversée", summary: "" },
  { id: "stationnaire", title: "Stationnaire et pilote", summary: "" },
  { id: "deux-drones", title: "Deux drones", summary: "" },
  { id: "noeud-tombe", title: "Nœud qui tombe", summary: "" },
];

const EMISSIONS: { value: EmissionKind; text: string }[] = [
  { value: "dji24", text: "DJI 2,4 GHz" },
  { value: "dji58", text: "DJI 5,8 GHz" },
  { value: "wifi-parrot", text: "Wi-Fi Parrot 2,4 GHz" },
  { value: "elrs868", text: "ELRS 868 MHz (en retrait)" },
  { value: "crossfire", text: "Crossfire 868 MHz (en retrait)" },
  { value: "elrs433", text: "ELRS 433 MHz (en retrait)" },
];

const FEATURED_SCENARIO = "mixte-24-58";

type SliderSpec<K extends string> = { key: K; label: string; min: number; max: number; step: number; unit?: string; digits?: number };

const SIM_SLIDERS: SliderSpec<keyof SimParams>[] = [
  { key: "noiseFloorDb", label: "Plancher de bruit", min: -110, max: -70, step: 1, unit: "dB" },
  { key: "shadowingSigmaDb", label: "Ombrage", min: 0, max: 14, step: 0.5, unit: "dB", digits: 1 },
  { key: "shadowingCorrM", label: "Corrélation ombrage", min: 5, max: 200, step: 5, unit: "m" },
  { key: "pathLossExponent", label: "Exposant de propagation", min: 1.6, max: 4, step: 0.1, digits: 1 },
  { key: "calibrationSigmaDb", label: "Erreur de calibration", min: 0, max: 8, step: 0.5, unit: "dB", digits: 1 },
  { key: "compassErrorDeg", label: "Erreur de boussole", min: 0, max: 40, step: 1, unit: "°" },
  { key: "packetLoss", label: "Pertes 4G", min: 0, max: 0.5, step: 0.01, digits: 2 },
  { key: "latencyMeanMs", label: "Latence moyenne", min: 0, max: 800, step: 10, unit: "ms" },
  { key: "latencyJitterMs", label: "Gigue", min: 0, max: 400, step: 10, unit: "ms" },
  { key: "timeScale", label: "Vitesse du temps", min: 0.25, max: 4, step: 0.25, unit: "x", digits: 2 },
];

const FUSION_SLIDERS: SliderSpec<keyof FusionParams>[] = [
  { key: "pathLossExponent", label: "Exposant supposé", min: 1.6, max: 4, step: 0.1, digits: 1 },
  { key: "shadowingSigmaDb", label: "Ombrage supposé", min: 1, max: 14, step: 0.5, unit: "dB", digits: 1 },
  { key: "bearingSigmaFloorDeg", label: "Écart mini relèvement", min: 2, max: 40, step: 1, unit: "°" },
  { key: "forgetting", label: "Mémoire (oubli)", min: 0.5, max: 0.99, step: 0.01, digits: 2 },
  { key: "rssTemperature", label: "Température RSS", min: 0.5, max: 4, step: 0.1, digits: 1 },
  { key: "maxSpeedMs", label: "Vitesse max drone", min: 2, max: 60, step: 1, unit: "m/s" },
  { key: "assumedAltM", label: "Altitude supposée", min: 0, max: 300, step: 5, unit: "m" },
  { key: "cellM", label: "Maille de la grille", min: 5, max: 40, step: 5, unit: "m" },
];

export function simPanel(store: AppStore, connection: Connection, editor: SimEditor, mapCenter: () => { lat: number; lon: number }): HTMLElement {
  const control = connection.control.bind(connection);

  const enabled = toggle("Simulateur actif", store.get().server?.sim?.isEnabled ?? true, (isEnabled) => control({ action: "setSimEnabled", isEnabled }));
  const scenarioBox = h("div", { class: "scenarios" });
  const renderScenarios = (scenarios: ScenarioInfo[], current: string | null) => {
    const list = [...(scenarios.length > 0 ? scenarios : FALLBACK_SCENARIOS)].sort((a, b) => Number(b.id === FEATURED_SCENARIO) - Number(a.id === FEATURED_SCENARIO));
    scenarioBox.replaceChildren(
      ...list.map((scenario) =>
        h(
          "button",
          { type: "button", class: scenario.id === FEATURED_SCENARIO ? "scenario vedette" : "scenario", "aria-pressed": scenario.id === current ? "true" : "false", title: scenario.summary || null, onclick: () => control({ action: "loadScenario", scenarioId: scenario.id }) },
          scenario.title,
        ),
      ),
    );
  };
  const hereButton = button("Amener la simulation ici", () => {
    const pose = store.get().pose;
    const target = pose ?? mapCenter();
    control({ action: "recenter", lat: target.lat, lon: target.lon });
  });
  const hereHint = h("small", { class: "aide" });

  const toolHint = h("p", { class: "aide outil-aide" });
  const toolButtons: { tool: Tool; text: string; isRetired?: boolean }[] = [
    { tool: { kind: "deplacer" }, text: "Déplacer" },
    { tool: { kind: "agent", antenna: "omni", sdr: "none", agentClass: "phone-wifi" }, text: "+ Téléphone seul" },
    { tool: { kind: "agent", antenna: "omni", sdr: "none", agentClass: "pc-wifi" }, text: "+ PC Wi-Fi" },
    { tool: { kind: "agent", antenna: "omni", sdr: "hackrf", agentClass: "sdr-wide" }, text: "+ PC HackRF" },
    { tool: { kind: "agent", antenna: "directive", sdr: "hackrf", agentClass: "sdr-wide" }, text: "+ PC HackRF directif" },
    { tool: { kind: "drone", emission: "dji24", altM: 60 }, text: "+ Drone" },
    { tool: { kind: "pilote", emission: "dji24" }, text: "+ Pilote" },
    { tool: { kind: "agent", antenna: "omni", sdr: "rtlsdr", agentClass: "sdr-narrow" }, text: "+ RTL-SDR omni", isRetired: true },
    { tool: { kind: "agent", antenna: "directive", sdr: "rtlsdr", agentClass: "sdr-narrow" }, text: "+ RTL-SDR directif", isRetired: true },
  ];
  let emission: EmissionKind = "dji24";
  let droneAlt = 60;
  const toolBox = h("div", { class: "outils", role: "toolbar", "aria-label": "Outils de simulation" });
  const retiredBox = h("div", { class: "outils", role: "toolbar", "aria-label": "Agents en retrait" });
  const toolEls = toolButtons.map(({ tool, text, isRetired }) =>
    h(
      "button",
      {
        type: "button",
        class: isRetired ? "en-retrait" : null,
        "data-outil": toolKey(tool),
        onclick: () => {
          if (tool.kind === "drone") editor.setTool({ ...tool, emission, altM: droneAlt });
          else if (tool.kind === "pilote") editor.setTool({ ...tool, emission });
          else editor.setTool(tool);
        },
      },
      text,
    ),
  );
  toolEls.forEach((element, index) => (toolButtons[index]?.isRetired ? retiredBox : toolBox).append(element));
  const retiredTools = h("details", { class: "retrait" }, h("summary", {}, "En retrait : RTL-SDR et 868 MHz"), retiredBox);
  const emissionSelect = select("Émission", EMISSIONS, emission, (value) => (emission = value));
  const altSlider = slider({ label: "Altitude du drone ajouté", min: 0, max: 300, step: 5, value: droneAlt, unit: "m", onCommit: (value) => (droneAlt = value) });

  const selection = h("div", { class: "selection" });

  const simSliders = new Map<keyof SimParams, Slider>();
  const radioGroup = fieldset("Radio simulée");
  for (const spec of SIM_SLIDERS) {
    const item = slider({ ...spec, value: store.get().server?.sim?.params[spec.key] ?? spec.min, onCommit: (value) => control({ action: "setSimParams", params: { [spec.key]: value } }) });
    simSliders.set(spec.key, item);
    radioGroup.append(item.element);
  }

  const fusionSliders = new Map<keyof FusionParams, Slider>();
  const fusionGroup = fieldset("Fusion");
  const useRss = toggle("Utiliser les puissances (RSS)", true, (value) => control({ action: "setFusionParams", params: { useRss: value } }));
  const useBearings = toggle("Utiliser les relèvements", true, (value) => control({ action: "setFusionParams", params: { useBearings: value } }));
  fusionGroup.append(useRss.element, useBearings.element);
  for (const spec of FUSION_SLIDERS) {
    const item = slider({ ...spec, value: Number(store.get().server?.fusion?.[spec.key] ?? spec.min), onCommit: (value) => control({ action: "setFusionParams", params: { [spec.key]: value } }) });
    fusionSliders.set(spec.key, item);
    fusionGroup.append(item.element);
  }

  const truth = toggle("Afficher la vérité terrain", store.get().settings.showTruth, (value) => updateSettings(store, { showTruth: value }));
  const truthErrors = h("ul", { class: "erreurs" });

  const recordState = h("p", { class: "aide" });
  const recordButton = button("Enregistrer", () => {
    const isRecording = Boolean(store.get().server?.recording?.file);
    control({ action: isRecording ? "stopRecording" : "startRecording" });
  });
  const replayFile = h("input", { type: "text", value: "exemple.jsonl", "aria-label": "Fichier de session", list: "sessions-connues" });
  const sessionsList = h("datalist", { id: "sessions-connues" });
  let replaySpeed = 1;
  const speedSelect = select("Vitesse", [
    { value: "0.5", text: "0,5x" },
    { value: "1", text: "1x" },
    { value: "2", text: "2x" },
    { value: "4", text: "4x" },
  ] as const, "1", (value) => (replaySpeed = Number(value)));
  const replayProgress = h("progress", { max: 1, value: 0, "aria-label": "Avancement du rejeu" });
  const replayText = h("p", { class: "aide" });
  const pauseButton = button("Pause", () => control({ action: "pauseReplay", isPaused: !store.get().server?.replay?.isPaused }));
  const replayButton = button("Rejouer", () => {
    if (store.get().server?.replay?.isReplaying) control({ action: "stopReplay" });
    else control({ action: "startReplay", file: replayFile.value, speed: replaySpeed });
  });
  void apiFetch("/api/sessions")
    .then((response) => (response.ok ? response.json() : []))
    .then((files: unknown) => {
      if (!Array.isArray(files)) return;
      const names = files.map((entry: unknown) => (typeof entry === "string" ? entry : typeof entry === "object" && entry !== null && "file" in entry ? String((entry as { file: unknown }).file) : null));
      sessionsList.replaceChildren(...names.filter((name): name is string => name !== null).map((name) => h("option", { value: name })));
    })
    .catch(() => undefined);

  const root = h(
    "section",
    { class: "panneau simulation", "aria-label": "Simulation" },
    fieldset("Scénario", enabled.element, scenarioBox, hereButton, hereHint),
    fieldset("Outils sur la carte", toolBox, emissionSelect, altSlider.element, retiredTools, toolHint, selection),
    fieldset("Vérité terrain", truth.element, truthErrors),
    radioGroup,
    fusionGroup,
    fieldset(
      "Enregistrement et rejeu",
      h("div", { class: "rangee" }, recordButton, button("Effacer les pistes", () => control({ action: "resetTracks" }))),
      recordState,
      h("div", { class: "rangee" }, replayFile, sessionsList),
      speedSelect,
      h("div", { class: "rangee" }, replayButton, pauseButton),
      replayProgress,
      replayText,
    ),
  );

  const renderTool = () => {
    const { tool } = editor.state.get();
    for (const element of toolEls) {
      const key = element.dataset.outil ?? "";
      const current = toolKey(tool);
      element.setAttribute("aria-pressed", key === current ? "true" : "false");
    }
    const hints: Record<Tool["kind"], string> = {
      deplacer: "Glisse les agents simulés et les émetteurs sur la carte. Clique un élément pour le choisir.",
      agent: "Clique sur la carte pour poser l'agent.",
      drone: "Clique sur la carte pour poser le drone.",
      pilote: "Clique sur la carte pour poser le pilote.",
      trajectoire: "Clique les points de passage, puis Terminer.",
    };
    setText(toolHint, hints[tool.kind]);
    renderSelection(store.get());
  };

  const renderSelection = (state: AppState) => {
    const sim = state.server?.sim;
    const node = state.server?.nodes.find((item) => item.nodeId === state.selectedNodeId && (item.isSimulated || item.kind === "sim"));
    const emitter = sim?.emitters.find((item) => item.emitterId === state.selectedEmitterId);
    const { tool } = editor.state.get();
    if (tool.kind === "trajectoire") {
      selection.replaceChildren(
        h("p", {}, `Trajectoire : ${tool.points.length} point(s)`),
        h("div", { class: "rangee" }, button("Terminer", () => editor.finishPath()), button("Annuler", () => editor.setTool({ kind: "deplacer" }))),
      );
      return;
    }
    if (node) {
      const heading = slider({ label: "Cap de l'antenne", min: 0, max: 359, step: 1, value: node.headingDeg ?? 0, unit: "°", onCommit: (value) => control({ action: "setAgentHeading", nodeId: node.nodeId, headingDeg: value }) });
      selection.replaceChildren(
        h("p", {}, h("b", {}, node.name), " choisi"),
        heading.element,
        h(
          "div",
          { class: "rangee" },
          button("Trajectoire", () => editor.setTool({ kind: "trajectoire", targetId: node.nodeId, targetKind: "agent", points: [] })),
          button(node.online === false ? "Relever" : "Faire tomber", () => control({ action: "failAgent", nodeId: node.nodeId, isFailed: node.online !== false })),
          button("Supprimer", () => control({ action: "removeAgent", nodeId: node.nodeId }), "danger"),
        ),
      );
      return;
    }
    if (emitter) {
      const alt = slider({ label: "Altitude", min: 0, max: 300, step: 5, value: emitter.altM, unit: "m", onCommit: (value) => control({ action: "setEmitterAlt", emitterId: emitter.emitterId, altM: value }) });
      const speed = slider({ label: "Vitesse sur trajectoire", min: 1, max: 30, step: 1, value: editor.state.get().pathSpeedMs, unit: "m/s", onCommit: (value) => editor.state.set({ pathSpeedMs: value }) });
      selection.replaceChildren(
        h("p", {}, h("b", {}, emitter.name), ` choisi (${EMISSIONS.find((item) => item.value === emitter.emission)?.text ?? emitter.emission})`),
        alt.element,
        speed.element,
        ...(emitter.kind === "drone" ? [remoteIdControls(emitter, control)] : []),
        h(
          "div",
          { class: "rangee" },
          button("Trajectoire", () => editor.setTool({ kind: "trajectoire", targetId: emitter.emitterId, targetKind: "emetteur", points: [] })),
          button("Supprimer", () => control({ action: "removeEmitter", emitterId: emitter.emitterId }), "danger"),
        ),
      );
      return;
    }
    selection.replaceChildren(h("p", { class: "aide" }, "Aucun élément simulé choisi."));
  };

  let lastScenarioKey = "";
  const renderState = (state: AppState) => {
    const sim = state.server?.sim;
    const scenarioKey = `${state.scenarios.map((s) => s.id).join()}|${sim?.scenarioId}`;
    if (scenarioKey !== lastScenarioKey) {
      lastScenarioKey = scenarioKey;
      renderScenarios(state.scenarios, sim?.scenarioId ?? null);
    }
    enabled.setValue(sim?.isEnabled ?? false);
    setText(hereHint, state.pose ? "Centre sur ta position GPS." : "Pas de GPS ici : centre sur le milieu de la carte.");
    if (sim) for (const [key, item] of simSliders) item.setValue(sim.params[key]);
    const fusion = state.server?.fusion;
    if (fusion) {
      for (const [key, item] of fusionSliders) item.setValue(Number(fusion[key]));
      useRss.setValue(fusion.useRss);
      useBearings.setValue(fusion.useBearings);
    }
    truth.setValue(state.settings.showTruth);
    truthErrors.replaceChildren(
      ...(state.server?.tracks ?? [])
        .filter((track) => track.errorM !== null && track.errorM !== undefined)
        .map((track) => h("li", {}, `${track.trackId} : erreur ${formatDistance(track.errorM)}${track.estimate ? `, CEP50 annoncé ${formatDistance(track.estimate.cep50M)}` : ""}`)),
    );
    const recording = state.server?.recording;
    recordButton.textContent = recording?.file ? "Arrêter l'enregistrement" : "Enregistrer";
    recordButton.classList.toggle("actif", Boolean(recording?.file));
    setText(recordState, recording?.file ? `En cours : ${recording.file}, ${recording.messageCount} messages` : "Pas d'enregistrement en cours.");
    const replay = state.server?.replay;
    replayButton.textContent = replay?.isReplaying ? "Arrêter le rejeu" : "Rejouer";
    pauseButton.disabled = !replay?.isReplaying;
    pauseButton.textContent = replay?.isPaused ? "Reprendre" : "Pause";
    replayProgress.value = replay && replay.durationMs > 0 ? replay.positionMs / replay.durationMs : 0;
    setText(replayText, replay?.isReplaying ? `${replay.file} à ${replay.speed}x, ${Math.round(replay.positionMs / 1000)} s sur ${Math.round(replay.durationMs / 1000)} s` : `Dernier état reçu ${state.server ? formatClock(state.server.t) : "--"}`);
  };

  editor.state.subscribe(renderTool);
  store.subscribe((state, previous) => {
    if (state.server !== previous.server || state.scenarios !== previous.scenarios || state.settings !== previous.settings || state.pose !== previous.pose) renderState(state);
    if (state.selectedNodeId !== previous.selectedNodeId || state.selectedEmitterId !== previous.selectedEmitterId) renderSelection(state);
  });
  renderTool();
  renderState(store.get());
  return root;
}

function toolKey(tool: Tool): string {
  return `${tool.kind}${"antenna" in tool ? `-${tool.antenna}-${tool.sdr}-${tool.agentClass ?? ""}` : ""}`;
}

const TRANSPORTS = [
  { value: "ble4", text: "Bluetooth 4 (legacy)" },
  { value: "ble5", text: "Bluetooth 5 (longue portée)" },
  { value: "wifi-beacon", text: "Balise Wi-Fi" },
  { value: "wifi-nan", text: "Wi-Fi NAN" },
] as const;

function remoteIdControls(emitter: SimEmitterState, control: (command: ControlCommand) => boolean): HTMLElement {
  let current: SimRemoteId = emitter.remoteId ?? { isEnabled: false, transport: "ble4", spoofOffsetM: 0 };
  const send = (patch: Partial<SimRemoteId>) => {
    current = { ...current, ...patch };
    control({ action: "setEmitterRemoteId", emitterId: emitter.emitterId, remoteId: current });
  };
  const isKnown = TRANSPORTS.some((item) => item.value === current.transport);
  const options = isKnown ? TRANSPORTS : [...TRANSPORTS, { value: current.transport, text: current.transport }];
  const enabled = toggle("Émet son Remote ID", current.isEnabled, (isEnabled) => send({ isEnabled }));
  const transport = select("Transport", options as readonly { value: string; text: string }[], current.transport, (value) => send({ transport: value }));
  const spoof = slider({ label: "Décalage annoncé (usurpation)", min: 0, max: 1500, step: 25, value: current.spoofOffsetM, unit: "m", onCommit: (value) => send({ spoofOffsetM: value }) });
  const hint = h(
    "p",
    { class: "aide" },
    emitter.remoteId === undefined ? "Le serveur ne renvoie pas encore l'état Remote ID de cet émetteur." : current.spoofOffsetM > 0 ? "Le drone annonce une position décalée : la carte doit le marquer suspect." : "Le drone annonce sa vraie position.",
  );
  return h("div", { class: "remote-id" }, h("h4", {}, "Remote ID"), enabled.element, transport, spoof.element, hint);
}
