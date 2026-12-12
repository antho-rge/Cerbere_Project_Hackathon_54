import { formatMhz } from "../../shared/bands.ts";
import type { NodeState } from "../../shared/protocol.ts";
import type { Connection } from "../net/connection.ts";
import type { AppStore } from "../state/appState.ts";
import { binAt, fractionOf, frameRate, freqAt, gridValue, heldGrid, HISTORY_ROWS, ROW_MS, SpectrumBank, type BandHistory } from "../state/spectrumBank.ts";
import { h, markSegment, segmented, setText } from "./dom.ts";

const RANGE_DB = 45;
const RAMP_STOPS: readonly [number, string][] = [
  [0, "--surface"],
  [0.3, "--filet-fort"],
  [0.55, "--encre-3"],
  [0.78, "--encre"],
  [1, "--menace"],
];

type Rgb = [number, number, number];

type BandView = {
  key: string;
  root: HTMLElement;
  title: HTMLElement;
  rate: HTMLElement;
  trace: HTMLCanvasElement;
  waterfall: HTMLCanvasElement;
  cursor: HTMLElement;
  readout: HTMLElement;
  axis: HTMLElement;
  offscreen: HTMLCanvasElement;
  image: ImageData | null;
  hover: { fraction: number; row: number | null } | null;
};

function parseColor(value: string): Rgb {
  const hex = value.trim().replace("#", "");
  if (/^[0-9a-f]{6}/i.test(hex)) {
    const number = Number.parseInt(hex.slice(0, 6), 16);
    return [(number >> 16) & 255, (number >> 8) & 255, number & 255];
  }
  const parts = value.match(/\d+(\.\d+)?/g)?.map(Number) ?? [128, 128, 128];
  return [parts[0] ?? 128, parts[1] ?? 128, parts[2] ?? 128];
}

function buildRamp(element: Element): Uint8ClampedArray {
  const style = getComputedStyle(element);
  const stops = RAMP_STOPS.map(([at, name]) => [at, parseColor(style.getPropertyValue(name) || "#888888")] as const);
  const ramp = new Uint8ClampedArray(256 * 3);
  for (let index = 0; index < 256; index += 1) {
    const level = index / 255;
    const upper = stops.findIndex(([at]) => at >= level);
    const [highAt, high] = stops[Math.max(1, upper)]!;
    const [lowAt, low] = stops[Math.max(0, Math.max(1, upper) - 1)]!;
    const mix = highAt === lowAt ? 0 : (level - lowAt) / (highAt - lowAt);
    for (let channel = 0; channel < 3; channel += 1) ramp[index * 3 + channel] = low[channel]! + (high[channel]! - low[channel]!) * mix;
  }
  return ramp;
}

function fitCanvas(canvas: HTMLCanvasElement): CanvasRenderingContext2D | null {
  const ratio = Math.min(2, window.devicePixelRatio || 1);
  const width = Math.max(1, Math.round(canvas.clientWidth * ratio));
  const height = Math.max(1, Math.round(canvas.clientHeight * ratio));
  if (canvas.width !== width || canvas.height !== height) {
    canvas.width = width;
    canvas.height = height;
  }
  return canvas.getContext("2d");
}

function levelOf(value: number, floor: number): number {
  return Math.max(0, Math.min(1, (value - floor) / RANGE_DB));
}

function drawTrace(view: BandView, history: BandHistory, colors: { ink: string; faint: string; grid: string; threat: string; text: string; paper: string }): void {
  const context = fitCanvas(view.trace);
  if (!context) return;
  const { width, height } = view.trace;
  const ratio = Math.min(2, window.devicePixelRatio || 1);
  const floor = history.floorDb - 5;
  const top = floor + RANGE_DB + 5;
  const y = (value: number) => height - ((Math.max(floor, Math.min(top, value)) - floor) / (top - floor)) * height;
  context.clearRect(0, 0, width, height);
  context.strokeStyle = colors.grid;
  context.lineWidth = 1;
  for (let step = 10; step < RANGE_DB + 5; step += 10) {
    const row = Math.round(y(floor + step)) + 0.5;
    context.beginPath();
    context.moveTo(0, row);
    context.lineTo(width, row);
    context.stroke();
  }
  for (const mark of history.marks) {
    const left = fractionOf(history, mark.freqHz - mark.bwHz / 2) * width;
    const right = fractionOf(history, mark.freqHz + mark.bwHz / 2) * width;
    context.fillStyle = colors.threat;
    context.globalAlpha = 0.12;
    context.fillRect(left, 0, Math.max(2, right - left), height);
    context.globalAlpha = 1;
    if (mark.label) {
      context.fillStyle = colors.threat;
      context.font = `600 ${10.5 * ratio}px "Satoshi", sans-serif`;
      context.fillText(mark.label, Math.min(width - 40 * ratio, left + 3 * ratio), 12 * ratio);
    }
  }
  const line = (values: Float32Array, color: string, lineWidth: number) => {
    context.beginPath();
    let isOpen = false;
    for (let index = 0; index < history.width; index += 1) {
      const value = values[index]!;
      if (!Number.isFinite(value)) {
        isOpen = false;
        continue;
      }
      const x = (index / Math.max(1, history.width - 1)) * width;
      if (isOpen) context.lineTo(x, y(value));
      else context.moveTo(x, y(value));
      isOpen = true;
    }
    context.strokeStyle = color;
    context.lineWidth = lineWidth;
    context.stroke();
  };
  line(history.peak, colors.faint, ratio);
  line(history.latest, colors.ink, 1.25 * ratio);
  context.fillStyle = colors.text;
  context.font = `${10.5 * ratio}px "Satoshi", sans-serif`;
  context.strokeStyle = colors.paper;
  context.lineWidth = 3 * ratio;
  context.lineJoin = "round";
  const label = (text: string, yText: number) => {
    context.strokeText(text, 4 * ratio, yText);
    context.fillText(text, 4 * ratio, yText);
  };
  label(`${Math.round(top)} dB`, 12 * ratio);
  label(`plancher ${Math.round(history.floorDb)} dB`, height - 3 * ratio);
}

function drawWaterfall(view: BandView, history: BandHistory, ramp: Uint8ClampedArray): void {
  const offscreen = view.offscreen;
  if (offscreen.width !== history.width || offscreen.height !== HISTORY_ROWS) {
    offscreen.width = history.width;
    offscreen.height = HISTORY_ROWS;
    view.image = null;
  }
  const offContext = offscreen.getContext("2d");
  if (!offContext) return;
  const image = view.image ?? offContext.createImageData(history.width, HISTORY_ROWS);
  view.image = image;
  const floor = history.floorDb;
  const shown = heldGrid(history);
  for (let index = 0; index < shown.length; index += 1) {
    const value = shown[index]!;
    const offset = index * 4;
    if (Number.isNaN(value)) {
      image.data[offset + 3] = 0;
      continue;
    }
    const lut = Math.round(levelOf(value, floor) * 255) * 3;
    image.data[offset] = ramp[lut]!;
    image.data[offset + 1] = ramp[lut + 1]!;
    image.data[offset + 2] = ramp[lut + 2]!;
    image.data[offset + 3] = 255;
  }
  offContext.putImageData(image, 0, 0);
  const context = fitCanvas(view.waterfall);
  if (!context) return;
  context.clearRect(0, 0, view.waterfall.width, view.waterfall.height);
  context.imageSmoothingEnabled = false;
  context.drawImage(offscreen, 0, 0, view.waterfall.width, view.waterfall.height);
}

function readoutText(history: BandHistory, hover: BandView["hover"]): string {
  if (!hover) {
    let best = -1;
    for (let index = 0; index < history.width; index += 1) if (Number.isFinite(history.latest[index]!) && (best < 0 || history.latest[index]! > history.latest[best]!)) best = index;
    if (best < 0) return "";
    const fraction = best / Math.max(1, history.width - 1);
    return `crête ${formatMhz(freqAt(history, fraction))}  ${Math.round(history.latest[best]!)} dB`;
  }
  const bin = binAt(history, hover.fraction);
  const freq = formatMhz(freqAt(history, hover.fraction));
  if (hover.row === null) return `${freq}  ${Number.isFinite(history.latest[bin]!) ? Math.round(history.latest[bin]!) : "--"} dB, crête ${Number.isFinite(history.peak[bin]!) ? Math.round(history.peak[bin]!) : "--"} dB`;
  const value = gridValue(history, hover.row, bin);
  const agoS = Math.round((hover.row * ROW_MS) / 1000);
  return `${freq}  ${Number.isNaN(value) ? "rien reçu" : `${Math.round(value)} dB`}, il y a ${agoS} s`;
}

const BAND_LABELS: Record<string, string> = { "433": "433 MHz", "868": "868 MHz", "915": "915 MHz", "1g2": "1,2 GHz", "2g4": "2,4 GHz", "5g2": "5,2 GHz", "5g8": "5,8 GHz" };

function bandLabel(history: BandHistory): string {
  const known = BAND_LABELS[history.band.toLowerCase()];
  if (known) return `Bande ${known}`;
  return /^\d+$/.test(history.band) ? `Autour de ${formatMhz(history.centerHz)}` : `Bande ${history.band}`;
}

function bandView(history: BandHistory, onHover: (view: BandView) => void): BandView {
  const title = h("b");
  const rate = h("span", { class: "spectre-cadence" });
  const trace = h("canvas", { class: "spectre", role: "img", "aria-label": `Spectre de la bande ${history.band}` });
  const waterfall = h("canvas", { class: "cascade", role: "img", "aria-label": `Cascade de la bande ${history.band}, deux minutes` });
  const cursor = h("i", { class: "spectre-curseur", hidden: true });
  const readout = h("p", { class: "spectre-lecture mono", "aria-live": "off" });
  const axis = h("div", { class: "spectre-axe" }, h("span"), h("span"), h("span"));
  const stack = h("div", { class: "spectre-pile" }, trace, waterfall, cursor, h("span", { class: "cascade-temps haut" }, "maintenant"), h("span", { class: "cascade-temps bas" }, "−2 min"));
  const root = h("section", { class: "spectre-bande", "data-bande": history.band }, h("header", { class: "spectre-titre" }, title, rate), stack, axis, readout);
  const view: BandView = { key: history.key, root, title, rate, trace, waterfall, cursor, readout, axis, offscreen: document.createElement("canvas"), image: null, hover: null };
  const track = (event: PointerEvent, canvas: HTMLCanvasElement, isWaterfall: boolean) => {
    const rect = canvas.getBoundingClientRect();
    const fraction = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
    const row = isWaterfall ? Math.max(0, Math.min(HISTORY_ROWS - 1, Math.floor(((event.clientY - rect.top) / rect.height) * HISTORY_ROWS))) : null;
    view.hover = { fraction, row };
    cursor.hidden = false;
    cursor.style.left = `${(fraction * 100).toFixed(2)}%`;
    onHover(view);
  };
  const leave = () => {
    view.hover = null;
    cursor.hidden = true;
    onHover(view);
  };
  for (const [canvas, isWaterfall] of [[trace, false], [waterfall, true]] as const) {
    canvas.addEventListener("pointermove", (event) => track(event, canvas, isWaterfall));
    canvas.addEventListener("pointerdown", (event) => track(event, canvas, isWaterfall));
    canvas.addEventListener("pointerleave", leave);
  }
  return view;
}

function isSdrStation(node: NodeState): boolean {
  if (node.kind === "ui") return false;
  if (node.kind === "sdr") return true;
  const sdr = node.caps?.sdr;
  return Boolean(sdr && sdr !== "none") || node.agentClass === "sdr-wide" || node.agentClass === "sdr-narrow";
}

export function spectrumLive(store: AppStore, connection: Connection): { element: HTMLElement; setActive: (isActive: boolean) => void } {
  const bank = new SpectrumBank();
  const views = new Map<string, BandView>();
  let isActive = false;
  let isPaused = false;
  let chosen: string | null = null;
  let watched = "";
  let frame: number | null = null;
  let ramp: Uint8ClampedArray | null = null;
  let pickerKey = "";

  const pickerHost = h("div", { class: "spectre-postes" });
  const pause = h("button", { type: "button", "aria-pressed": "false" }, "Pause");
  const clearPeaks = h("button", { type: "button" }, "Effacer les crêtes");
  const bands = h("div", { class: "spectre-bandes" });
  const empty = h("p", { class: "vide" });
  const element = h(
    "section",
    { class: "panneau spectre-panneau", "aria-label": "Spectre en direct" },
    pickerHost,
    h("div", { class: "spectre-commandes" }, pause, clearPeaks),
    bands,
    empty,
  );

  const candidates = (): NodeState[] => {
    const nodes = store.get().server?.nodes ?? [];
    const withFrames = new Set(bank.nodeIds());
    return nodes.filter((node) => (isSdrStation(node) && node.online !== false) || withFrames.has(node.nodeId));
  };

  const watch = () => {
    const wanted = isActive && chosen ? chosen : "";
    if (wanted === watched || store.get().connection !== "ouvert") return;
    const isSent = connection.control({ action: "watchSpectrum", nodeIds: wanted ? [wanted] : [] });
    if (isSent) watched = wanted;
  };

  const choose = (nodeId: string | null) => {
    if (nodeId === chosen) return;
    chosen = nodeId;
    for (const view of views.values()) view.root.remove();
    views.clear();
    watch();
    schedule();
  };

  const renderPicker = () => {
    const list = candidates();
    if (!chosen || !list.some((node) => node.nodeId === chosen)) {
      const selected = store.get().selectedNodeId;
      choose(list.find((node) => node.nodeId === selected)?.nodeId ?? list[0]?.nodeId ?? null);
    }
    const key = JSON.stringify([list.map((node) => [node.nodeId, node.name]), chosen]);
    if (key === pickerKey) return;
    pickerKey = key;
    if (list.length <= 1) {
      pickerHost.replaceChildren(list[0] ? h("p", { class: "spectre-poste-seul" }, h("span", {}, "Poste"), h("b", {}, list[0].name)) : "");
    } else {
      const control = segmented("Poste SDR", list.map((node) => ({ value: node.nodeId, text: node.name })), chosen ?? "", (value) => {
        choose(value);
        markSegment(control, value);
      });
      pickerHost.replaceChildren(control);
    }
    empty.hidden = list.length > 0 || bank.nodeIds().length > 0;
    empty.textContent = "Aucun poste SDR en ligne. Un PC avec HackRF ou RSA306B envoie ici son spectre en continu, bande par bande.";
  };

  const draw = () => {
    frame = null;
    if (!isActive || element.offsetParent === null || !chosen) return;
    ramp ??= buildRamp(element);
    const style = getComputedStyle(element);
    const colors = {
      ink: style.getPropertyValue("--encre").trim(),
      faint: style.getPropertyValue("--encre-3").trim(),
      grid: style.getPropertyValue("--filet").trim(),
      threat: style.getPropertyValue("--menace").trim(),
      text: style.getPropertyValue("--encre-2").trim(),
      paper: style.getPropertyValue("--surface").trim(),
    };
    const histories = bank.bandsOf(chosen);
    for (const history of histories) {
      let view = views.get(history.key);
      if (!view) {
        view = bandView(history, (target) => {
          const current = bank.bandsOf(chosen ?? "").find((item) => item.key === target.key);
          if (current) setText(target.readout, readoutText(current, target.hover));
        });
        views.set(history.key, view);
        bands.append(view.root);
      }
      setText(view.title, bandLabel(history));
      const rate = frameRate(history);
      setText(view.rate, rate > 0 ? `${rate.toFixed(1).replace(".", ",")} images/s` : "");
      const spans = view.axis.querySelectorAll("span");
      setText(spans[0] ?? null, formatMhz(history.centerHz - history.spanHz / 2));
      setText(spans[1] ?? null, formatMhz(history.centerHz));
      setText(spans[2] ?? null, formatMhz(history.centerHz + history.spanHz / 2));
      drawTrace(view, history, colors);
      drawWaterfall(view, history, ramp);
      setText(view.readout, readoutText(history, view.hover));
    }
    const waiting = histories.length === 0;
    if (waiting && candidates().length > 0) {
      empty.hidden = false;
      empty.textContent = "En attente du flux de ce poste. S'il ne vient pas, vérifie qu'il balaie bien (onglet Agents).";
    } else if (!waiting) {
      empty.hidden = true;
    }
  };

  const schedule = () => {
    if (frame === null && isActive && !isPaused) frame = requestAnimationFrame(draw);
  };

  pause.addEventListener("click", () => {
    isPaused = !isPaused;
    pause.setAttribute("aria-pressed", isPaused ? "true" : "false");
    pause.textContent = isPaused ? "Reprendre" : "Pause";
    element.dataset.pause = isPaused ? "oui" : "non";
    schedule();
  });
  clearPeaks.addEventListener("click", () => {
    if (chosen) bank.clearPeaks(chosen);
    if (isPaused) draw();
    else schedule();
  });

  store.subscribe((state, previous) => {
    if (state.lastSpectrum !== previous.lastSpectrum && state.lastSpectrum && !isPaused) {
      bank.push(state.lastSpectrum);
      if (state.lastSpectrum.nodeId === chosen) schedule();
    }
    if (state.connection !== previous.connection) {
      if (state.connection !== "ouvert") watched = "";
      watch();
    }
    if (state.settings.version !== previous.settings.version) {
      ramp = null;
      schedule();
    }
    if (isActive && (state.server?.nodes !== previous.server?.nodes || state.selectedNodeId !== previous.selectedNodeId)) renderPicker();
  });

  const setActive = (next: boolean) => {
    if (next === isActive) return;
    isActive = next;
    if (isActive) renderPicker();
    watch();
    schedule();
  };
  return { element, setActive };
}
