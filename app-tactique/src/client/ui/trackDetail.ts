import { formatMhz } from "../../shared/bands.ts";
import { describeOffAxis } from "../../shared/cameraGeometry.ts";
import type { CameraPost, CaptureRef, DroneRecord, NodeState, SignalAnalysis, StationReport, TrackState } from "../../shared/protocol.ts";
import { reportExtras, reportFields } from "../map/reportsModel.ts";
import { precisionText, seenByOf, SOURCE_LABELS, trackTitle } from "../map/trackPrecision.ts";
import type { AppState, AppStore } from "../state/appState.ts";
import { loadCatalogue } from "../state/catalogue.ts";
import { captureDataUrl, captureMetaUrl, fetchTrackCaptures, fetchTrackHistory, formatBytes } from "../state/trackData.ts";
import { analysisRows, catalogueCandidates, FAMILY_NOTICE, FAMILY_TEXT, historySeries, identitySource, linkedDrone, motionText } from "../state/trackDetail.ts";
import { h } from "./dom.ts";
import { droneVisual } from "./droneVisual.ts";
import { formatAge, formatClock, formatCoordinates, formatDistance } from "./format.ts";
import { historyChart } from "./historyChart.ts";

export type TrackDetailActions = {
  back: () => void;
  focus: (track: TrackState) => void;
  launchTask: (track: TrackState) => void;
  openDrone: (drone: DroneRecord) => void;
  openCamera?: (cameraId: string) => void;
};

const STATUS_TEXT = { candidate: "à confirmer", confirmed: "confirmée", lost: "perdue" } as const;
const REFRESH_MS = 5000;

type NameOf = (nodeId: string) => string;

function facts(rows: ([string, string | Node] | null)[], className = "detail-faits"): HTMLElement | null {
  const kept = rows.filter((row): row is [string, string | Node] => row !== null);
  if (kept.length === 0) return null;
  return h("dl", { class: className }, ...kept.flatMap(([label, value]) => [h("dt", {}, label), h("dd", {}, value)]));
}

function section(title: string, ...children: (Node | null | false)[]): HTMLElement {
  return h("section", { class: "detail-rubrique" }, h("h3", {}, title), ...children);
}

function identitySection(track: TrackState, drone: DroneRecord | null, actions: TrackDetailActions): HTMLElement {
  const vendor = track.vendor ?? drone?.vendor ?? null;
  const model = track.model ?? drone?.model ?? null;
  const source = identitySource(track, drone);
  const droneLink = drone ? h("button", { type: "button", class: "lien", onclick: () => actions.openDrone(drone) }, drone.name || drone.droneId) : null;
  return section(
    "Identité",
    facts([
      ["Constructeur", vendor ?? "inconnu"],
      ["Modèle", model ?? "inconnu"],
      source ? ["Identifié par", source.text] : null,
      track.source ? ["Source", SOURCE_LABELS[track.source]] : null,
      track.uasId ? ["Remote ID", h("span", { class: "mono" }, track.uasId)] : null,
      track.mac ? ["MAC", h("span", { class: "mono" }, track.mac)] : null,
      track.ssid ? ["SSID", h("span", { class: "mono" }, track.ssid)] : null,
      droneLink ? ["Registre", droneLink] : null,
    ]),
  );
}

function camerasLine(track: TrackState, cameras: readonly CameraPost[], openCamera: ((cameraId: string) => void) | undefined): HTMLElement | null {
  const sightings = track.inViewOf ?? [];
  if (sightings.length === 0) return null;
  return h(
    "span",
    { class: "piste-cameras" },
    ...sightings.map((sighting) => {
      const name = cameras.find((camera) => camera.cameraId === sighting.cameraId)?.name ?? sighting.cameraId;
      const link = openCamera ? h("button", { type: "button", class: "lien", onclick: () => openCamera(sighting.cameraId) }, name) : h("b", {}, name);
      return h("span", {}, "dans le champ de ", link, `, à ${sighting.distanceM} m, ${describeOffAxis(sighting.offAxisDeg)}`);
    }),
  );
}

function positionSection(track: TrackState, nowT: number, names: NameOf, cameras: HTMLElement | null): HTMLElement {
  const estimate = track.estimate;
  const motion = motionText(track);
  const seenBy = seenByOf(track).map(names);
  return section(
    "Position",
    facts([
      ["Précision", precisionText(track)],
      track.positionSource === "annoncée" ? ["Source", `annoncée par le drone${track.announcedUasId ? ` ${track.announcedUasId}` : ""} (Remote ID), cohérente avec la mesure ; la zone reste celle de la mesure`] : track.positionSource === "mesurée" ? ["Source", "mesurée par les postes"] : null,
      estimate ? ["CEP50 / CEP90", `${formatDistance(estimate.cep50M)} / ${formatDistance(estimate.cep90M)}`] : null,
      estimate ? ["Coordonnées", h("span", { class: "mono" }, formatCoordinates(estimate.lat, estimate.lon))] : null,
      motion ? ["Déplacement", motion] : null,
      track.lastSeenT ? ["Dernière détection", `${formatClock(track.lastSeenT)}, ${formatAge(Math.max(0, nowT - track.lastSeenT))}`] : null,
      track.firstSeenT ? ["Première détection", formatClock(track.firstSeenT)] : null,
      ["Vue par", seenBy.length > 0 ? seenBy.join(", ") : "aucun poste"],
      cameras ? ["Caméras", cameras] : null,
    ]),
  );
}

function analysisBlock(analysis: SignalAnalysis): Node[] {
  const evidence = analysis.evidence ?? [];
  return [
    h("p", { class: "analyse-libelle" }, analysis.label),
    h(
      "p",
      { class: "aide analyse-famille" },
      `Famille : ${FAMILY_TEXT[analysis.family] ?? analysis.family}, confiance ${Math.round(analysis.confidence * 100)} %. `,
      h("span", {}, FAMILY_NOTICE),
    ),
    facts(analysisRows(analysis)) ?? h("span", { hidden: true }),
    evidence.length > 0 ? h("ul", { class: "indices", "aria-label": "Indices mesurés" }, ...evidence.map((item) => h("li", {}, item))) : h("span", { hidden: true }),
  ];
}

function signalSection(track: TrackState): HTMLElement | null {
  if (!track.analysis) return null;
  return section("Analyse du signal", ...analysisBlock(track.analysis));
}

function reportItem(report: StationReport, names: NameOf): HTMLElement {
  const extras = [
    ...reportExtras(report),
    report.analysis ? report.analysis.label : null,
    report.radialSpeedMs !== null && report.radialSpeedMs !== undefined && Number.isFinite(report.radialSpeedMs)
      ? `vitesse radiale ${report.radialSpeedMs >= 0 ? "+" : "−"}${Math.abs(report.radialSpeedMs).toFixed(1).replace(".", ",")} m/s (${report.radialSpeedMs >= 0 ? "s'éloigne" : "se rapproche"})`
      : null,
    report.rangeSource ? `distance ${report.rangeSource === "passive" ? "passive" : report.rangeSource === "radar" ? "radar" : "fusionnée"}` : null,
  ].filter((text): text is string => Boolean(text));
  return h("li", {}, h("b", {}, names(report.nodeId)), h("span", {}, reportFields(report).join(" · ")), ...extras.map((extra) => h("small", {}, extra)));
}

function reportsSection(track: TrackState, names: NameOf): HTMLElement | null {
  const reports = track.reports ?? [];
  if (reports.length === 0) return null;
  return section("Relevés par poste", h("ul", { class: "releves" }, ...reports.map((report) => reportItem(report, names))));
}

function captureItem(capture: CaptureRef, names: NameOf): HTMLElement {
  const detail = [
    formatMhz(capture.freqHz ?? capture.centerHz),
    `${(capture.rateHz / 1e6).toFixed(1).replace(".", ",")} Méch/s`,
    capture.durationMs !== null ? `${Math.round(capture.durationMs)} ms` : null,
    capture.format,
    formatBytes(capture.bytes),
  ].filter(Boolean);
  return h(
    "li",
    {},
    h("b", {}, `${formatClock(capture.t)}  ${names(capture.nodeId)}`),
    h("span", {}, detail.join(" · ")),
    capture.analysis ? h("small", {}, capture.analysis.label) : null,
    h(
      "span",
      { class: "extrait-liens" },
      h("a", { href: captureDataUrl(capture.captureId), download: `${capture.captureId}.sigmf-data` }, "Données"),
      h("a", { href: captureMetaUrl(capture.captureId), download: `${capture.captureId}.sigmf-meta` }, "Description SigMF"),
    ),
  );
}

type AsyncParts = { history: HTMLElement; captures: HTMLElement; catalogue: HTMLElement };

function asyncParts(): AsyncParts {
  return {
    history: section("Dans le temps", h("p", { class: "aide" }, "Lecture de l'historique…")),
    captures: section("Extraits I/Q", h("p", { class: "aide" }, "Recherche des extraits…")),
    catalogue: section("Protocoles compatibles", h("p", { class: "aide" }, "Lecture du catalogue…")),
  };
}

export function trackDetail(store: AppStore, actions: TrackDetailActions): { element: HTMLElement; show: (state: AppState, track: TrackState) => void; hide: () => void } {
  const back = h("button", { type: "button", class: "retour", onclick: actions.back }, "Toutes les pistes");
  const focusButton = h("button", { type: "button" }, "Centrer la carte");
  const taskButton = h("button", { type: "button", class: "principal" }, "Lancer une tâche");
  const head = h("header", { class: "detail-entete" });
  const body = h("div", { class: "detail-corps" });
  const parts = asyncParts();
  const element = h(
    "article",
    { class: "detail-piste", "aria-label": "Détail de la piste" },
    back,
    head,
    h("div", { class: "fiche-actions" }, focusButton, taskButton),
    body,
    parts.history,
    parts.captures,
    parts.catalogue,
  );
  let shownId: string | null = null;
  let lastKey = "";
  let visualKey = "";
  let timer: ReturnType<typeof setInterval> | null = null;
  let current: TrackState | null = null;
  focusButton.addEventListener("click", () => current && actions.focus(current));
  taskButton.addEventListener("click", () => current && actions.launchTask(current));

  const names = (): NameOf => {
    const map = new Map((store.get().server?.nodes ?? []).map((node: NodeState) => [node.nodeId, node.name]));
    return (nodeId) => map.get(nodeId) ?? nodeId;
  };

  const loadHistory = async (trackId: string) => {
    const result = await fetchTrackHistory(trackId);
    if (shownId !== trackId) return;
    if (result.state === "absent") {
      parts.history.hidden = true;
      return;
    }
    parts.history.hidden = false;
    const title = parts.history.querySelector("h3")!;
    if (result.state === "erreur") {
      parts.history.replaceChildren(title, h("p", { class: "aide" }, `Historique indisponible (${result.reason}). Nouvel essai dans quelques secondes.`));
      return;
    }
    const series = historySeries(result.value);
    parts.history.replaceChildren(title, series ? historyChart(series, names()) : h("p", { class: "aide" }, "Pas encore d'historique : les courbes se tracent dès les premiers relevés."));
  };

  const loadCaptures = async (trackId: string) => {
    const result = await fetchTrackCaptures(trackId);
    if (shownId !== trackId) return;
    if (result.state === "absent") {
      parts.captures.hidden = true;
      return;
    }
    parts.captures.hidden = false;
    const title = parts.captures.querySelector("h3")!;
    if (result.state === "erreur") {
      parts.captures.replaceChildren(title, h("p", { class: "aide" }, `Liste des extraits indisponible (${result.reason}).`));
      return;
    }
    const captures = [...result.value].sort((a, b) => b.t - a.t);
    parts.captures.replaceChildren(
      title,
      captures.length > 0
        ? h("ul", { class: "releves extraits" }, ...captures.map((capture) => captureItem(capture, names())))
        : h("p", { class: "aide" }, "Aucun extrait rattaché. Un poste SDR en envoie un par minute au plus ; « Lancer une tâche » puis « Capturer l'I/Q » en demande un tout de suite."),
    );
  };

  const loadCandidates = async (track: TrackState) => {
    const load = await loadCatalogue();
    if (shownId !== track.trackId) return;
    const title = parts.catalogue.querySelector("h3")!;
    if (load.state !== "pret") {
      parts.catalogue.hidden = true;
      return;
    }
    const candidates = catalogueCandidates(track, load.entries.values());
    parts.catalogue.hidden = candidates.length === 0;
    parts.catalogue.replaceChildren(
      title,
      h("p", { class: "aide" }, "Protocoles dont la signature ou la bande collent à cette piste. Ce sont des pistes de recherche, pas une identification."),
      h("ul", { class: "candidats" }, ...candidates.map((entry) => h("li", {}, h("b", {}, entry.nom), entry.modeles?.length ? h("small", {}, entry.modeles.slice(0, 3).join(", ")) : null))),
    );
  };

  const refresh = () => {
    if (!shownId || element.offsetParent === null) return;
    void loadHistory(shownId);
    void loadCaptures(shownId);
  };

  const show = (state: AppState, track: TrackState) => {
    current = track;
    const isNew = shownId !== track.trackId;
    const drone = linkedDrone(track, state.server?.drones ?? []);
    const nowT = state.server?.t ?? Date.now();
    if (isNew) {
      shownId = track.trackId;
      lastKey = "";
      visualKey = "";
      const fresh = asyncParts();
      parts.history.replaceWith(fresh.history);
      parts.captures.replaceWith(fresh.captures);
      parts.catalogue.replaceWith(fresh.catalogue);
      Object.assign(parts, fresh);
      void loadCandidates(track);
      if (timer) clearInterval(timer);
      timer = setInterval(refresh, REFRESH_MS);
      requestAnimationFrame(refresh);
      element.scrollIntoView?.({ block: "nearest" });
    }
    const hints = { vendor: track.vendor ?? drone?.vendor ?? null, model: track.model ?? drone?.model ?? null, signature: track.signature, protocolId: drone?.protocolId ?? null };
    const nextVisualKey = JSON.stringify(hints);
    const status = track.status ?? (track.confirmedBy.length >= 2 ? "confirmed" : "candidate");
    if (nextVisualKey !== visualKey) {
      visualKey = nextVisualKey;
      head.replaceChildren(
        droneVisual(hints, "fiche"),
        h("div", { class: "detail-titre" }, h("h2", {}, trackTitle(track)), h("p", {}, h("span", { class: "mono" }, `${track.trackId}  ${formatMhz(track.freqHz)}`), h("em", { "data-statut": status }, STATUS_TEXT[status]))),
      );
    } else {
      const em = head.querySelector("em");
      if (em && em.textContent !== STATUS_TEXT[status]) {
        em.textContent = STATUS_TEXT[status];
        em.dataset.statut = status;
      }
    }
    const key = JSON.stringify([
      track.label,
      track.vendor,
      track.model,
      track.source,
      track.uasId,
      track.mac,
      track.ssid,
      track.positionSource,
      track.announcedUasId,
      drone?.droneId,
      drone?.name,
      track.estimate ? [Math.round(track.estimate.cep50M), Math.round(track.estimate.cep90M), track.estimate.lat.toFixed(5), track.estimate.lon.toFixed(5)] : null,
      track.speedMs !== null && track.speedMs !== undefined ? Math.round(track.speedMs * 2) : null,
      track.courseDeg !== null && track.courseDeg !== undefined ? Math.round(track.courseDeg / 5) : null,
      track.lastSeenT ? Math.round((nowT - track.lastSeenT) / 5000) : null,
      seenByOf(track),
      track.analysis ? [track.analysis.t, track.analysis.label] : null,
      (track.reports ?? []).map((report) => [report.nodeId, Math.round(report.rssiDb), Math.round(report.rangeM ?? -1), Math.round(report.ageMs / 5000), report.analysis?.label]),
      track.inViewOf ?? [],
      (track.inViewOf ?? []).map((sighting) => state.server?.cameras?.find((camera) => camera.cameraId === sighting.cameraId)?.name),
    ]);
    taskButton.hidden = false;
    focusButton.disabled = !track.estimate && (track.reports ?? []).length === 0;
    if (key === lastKey) return;
    lastKey = key;
    const nameOf = names();
    body.replaceChildren(
      ...[identitySection(track, drone, actions), positionSection(track, nowT, nameOf, camerasLine(track, state.server?.cameras ?? [], actions.openCamera)), signalSection(track), reportsSection(track, nameOf)].filter((node): node is HTMLElement => node !== null),
    );
  };

  const hide = () => {
    shownId = null;
    current = null;
    if (timer) clearInterval(timer);
    timer = null;
  };

  return { element, show, hide };
}
