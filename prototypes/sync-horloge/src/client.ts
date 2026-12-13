import { ClockSync, schedulePings, type ClockEstimate, type PongMessage, type SyncSample } from "./clockSync";
import { simulatedClock, type SimulatedClock } from "./time";

type Point = { at: number; rawError: number; estimateError: number; bound: number; delay: number };

type Settings = { sim: string; skew: number; drift: number; window: number };

const historyMs = 120_000;
const nodeId = `n-${Math.random().toString(16).slice(2, 6)}`;
let points: Point[] = [];
let teardown = () => {};

const byId = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const form = byId<HTMLFormElement>("reglages");

function readSettings(): Settings {
  const data = new FormData(form);
  return {
    sim: String(data.get("sim")),
    skew: Number(data.get("skew")),
    drift: Number(data.get("drift")),
    window: Math.max(1, Number(data.get("window"))),
  };
}

function connect(settings: Settings) {
  teardown();
  points = [];
  const clock = simulatedClock(settings.skew, settings.drift);
  const sync = new ClockSync({ windowSize: settings.window, windowMs: settings.window * 1_000 });
  const protocol = location.protocol === "https:" ? "wss" : "ws";
  const socket = new WebSocket(`${protocol}://${location.host}/ws?sim=${settings.sim}`);
  let stopPings = () => {};
  let reportTimer: ReturnType<typeof setInterval> | undefined;

  socket.onopen = () => {
    byId("etat").textContent = `connecté, réseau ${settings.sim}`;
    socket.send(JSON.stringify({ type: "hello", nodeId, name: `page-${settings.sim}`, kind: "phone" }));
    stopPings = schedulePings(() => socket.send(JSON.stringify(sync.makePing(clock.now()))));
    reportTimer = setInterval(() => reportClock(socket, sync.estimate()), 5_000);
  };
  socket.onclose = () => (byId("etat").textContent = "déconnecté");
  socket.onmessage = (event) => {
    const message = JSON.parse(String(event.data));
    if (message.type !== "pong") return;
    const sample = sync.onPong(message as PongMessage, clock.now());
    const estimate = sync.estimate();
    if (sample && estimate) record(sample, estimate, clock);
  };
  teardown = () => {
    stopPings();
    clearInterval(reportTimer);
    socket.close();
  };
}

function reportClock(socket: WebSocket, estimate: ClockEstimate | null) {
  if (!estimate || socket.readyState !== WebSocket.OPEN) return;
  socket.send(JSON.stringify({ type: "clock", nodeId, ...estimate }));
}

function record(sample: SyncSample, estimate: ClockEstimate, clock: SimulatedClock) {
  const truth = clock.trueOffsetMs();
  const now = performance.now();
  points.push({
    at: now,
    rawError: sample.offsetMs - truth,
    estimateError: estimate.offsetMs - truth,
    bound: estimate.errorBoundMs,
    delay: sample.delayMs,
  });
  points = points.filter((point) => point.at >= now - historyMs);
  showNumbers(estimate, estimate.offsetMs - truth);
  drawErrorChart();
  drawDelayChart();
}

function showNumbers(estimate: ClockEstimate, error: number) {
  const ms = (value: number) => `${value.toFixed(2)} ms`;
  byId("offset").textContent = ms(estimate.offsetMs);
  byId("erreur").textContent = ms(error);
  byId("borne").textContent = ms(estimate.errorBoundMs);
  byId("delai").textContent = ms(estimate.delayMs);
  byId("gigue").textContent = ms(estimate.delayJitterMs);
  byId("gigueOffset").textContent = ms(estimate.offsetJitterMs);
  byId("derive").textContent = `${estimate.driftPpm.toFixed(1)} ppm`;
  byId("usage").textContent = `${estimate.usedCount} / ${estimate.sampleCount}`;
}

function cssColor(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function prepareCanvas(id: string) {
  const canvas = byId<HTMLCanvasElement>(id);
  const ratio = window.devicePixelRatio || 1;
  canvas.width = canvas.clientWidth * ratio;
  canvas.height = canvas.clientHeight * ratio;
  const context = canvas.getContext("2d")!;
  context.scale(ratio, ratio);
  return { context, width: canvas.clientWidth, height: canvas.clientHeight };
}

function axes(context: CanvasRenderingContext2D, width: number, height: number, min: number, max: number) {
  const pad = 44;
  const y = (value: number) => height - 18 - ((value - min) / (max - min || 1)) * (height - 30);
  const now = performance.now();
  const x = (at: number) => pad + ((at - (now - historyMs)) / historyMs) * (width - pad - 8);
  context.font = "11px ui-monospace, monospace";
  context.fillStyle = cssColor("--encre-2");
  context.strokeStyle = cssColor("--trait");
  for (let step = 0; step <= 4; step += 1) {
    const value = min + ((max - min) * step) / 4;
    context.beginPath();
    context.moveTo(pad, y(value));
    context.lineTo(width - 8, y(value));
    context.stroke();
    context.fillText(value.toFixed(1), 2, y(value) + 4);
  }
  context.fillText("-120 s", pad, height - 4);
  context.fillText("maintenant", width - 72, height - 4);
  return { x, y };
}

function polyline(context: CanvasRenderingContext2D, coords: [number, number][], color: string, width = 2) {
  context.strokeStyle = color;
  context.lineWidth = width;
  context.beginPath();
  coords.forEach(([px, py], index) => (index === 0 ? context.moveTo(px, py) : context.lineTo(px, py)));
  context.stroke();
  context.lineWidth = 1;
}

function drawErrorChart() {
  const { context, width, height } = prepareCanvas("graphErreur");
  if (points.length === 0) return;
  const recentBound = Math.max(...points.map((point) => point.bound));
  const rawSpread = Math.max(...points.map((point) => Math.abs(point.rawError)));
  const limit = Math.max(1, Math.min(rawSpread, recentBound * 3)) * 1.1;
  const { x, y } = axes(context, width, height, -limit, limit);
  const clamp = (value: number) => Math.max(-limit, Math.min(limit, value));
  context.fillStyle = cssColor("--encre-2");
  points.forEach((point) => context.fillRect(x(point.at) - 1.5, y(clamp(point.rawError)) - 1.5, 3, 3));
  polyline(context, points.map((point) => [x(point.at), y(clamp(point.bound))]), cssColor("--hydro"), 1);
  polyline(context, points.map((point) => [x(point.at), y(clamp(-point.bound))]), cssColor("--hydro"), 1);
  polyline(context, points.map((point) => [x(point.at), y(clamp(point.estimateError))]), cssColor("--magenta"));
}

function drawDelayChart() {
  const { context, width, height } = prepareCanvas("graphDelai");
  if (points.length === 0) return;
  const max = Math.max(1, ...points.map((point) => point.delay)) * 1.1;
  const { x, y } = axes(context, width, height, 0, max);
  polyline(context, points.map((point) => [x(point.at), y(point.delay)]), cssColor("--courbe"), 1.5);
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  connect(readSettings());
});

connect(readSettings());
