import type { AimAxis } from "../../shared/protocol.ts";
import type { Basemap, RenderMode, Settings, Version, View } from "./appState.ts";

const STORAGE_KEY = "app-tactique.reglages";
const NODE_KEY = "app-tactique.noeud";

const VERSION_ALIASES: Record<string, Version> = { jour: "jour", nuit: "nuit", clair: "jour", sombre: "nuit", "etat-major": "jour", instrument: "jour" };

export function versionFrom(value: unknown): Version | undefined {
  return typeof value === "string" ? VERSION_ALIASES[value] : undefined;
}
const VIEWS: readonly View[] = ["operateur", "commandement"];
const BASEMAPS: readonly Basemap[] = ["tactique", "plan-ign", "ortho", "opentopomap"];
const RENDERS: readonly RenderMode[] = ["heatmap", "ellipse", "point", "faisceaux", "combine"];
const AXES: readonly AimAxis[] = ["top", "back"];

function pick<T extends string>(allowed: readonly T[], value: unknown): T | undefined {
  return typeof value === "string" && (allowed as readonly string[]).includes(value) ? (value as T) : undefined;
}

function readStored(): Partial<Settings> {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    return raw ? (JSON.parse(raw) as Partial<Settings>) : {};
  } catch {
    return {};
  }
}

export function saveSettings(settings: Settings): void {
  try {
    const { version: _version, view: _view, isDialOnly: _isDialOnly, ...rest } = settings;
    localStorage.setItem(STORAGE_KEY, JSON.stringify(rest));
  } catch {
    return;
  }
}

export function defaultView(): View {
  return window.matchMedia("(min-width: 900px)").matches ? "commandement" : "operateur";
}

export function loadSettings(params: URLSearchParams): Settings {
  const stored = readStored();
  return {
    version: versionFrom(params.get("version")) ?? versionFrom(stored.version) ?? "jour",
    isDialOnly: params.get("version") === "instrument" || params.get("disposition") === "cadran",
    view: pick(VIEWS, params.get("vue")) ?? pick(VIEWS, params.get("view")) ?? defaultView(),
    basemap: pick(BASEMAPS, params.get("fond")) ?? pick(BASEMAPS, stored.basemap) ?? "tactique",
    render: pick(RENDERS, params.get("rendu")) ?? pick(RENDERS, stored.render) ?? "combine",
    aimAxis: pick(AXES, params.get("axe")) ?? pick(AXES, stored.aimAxis) ?? "top",
    smoothing: typeof stored.smoothing === "number" ? stored.smoothing : 2,
    headingOffsetDeg: typeof stored.headingOffsetDeg === "number" ? stored.headingOffsetDeg : 0,
    showTruth: params.get("verite") === "1" || stored.showTruth === true,
    isSoundOn: stored.isSoundOn === true,
    showCameras: stored.showCameras !== false,
    isFollowingMe: stored.isFollowingMe !== false,
    name: params.get("nom") ?? stored.name ?? randomCallsign(),
  };
}

export function loadNodeId(params: URLSearchParams, view: View): string {
  const forced = params.get("noeud");
  if (forced) return forced;
  const key = `${NODE_KEY}.${view}`;
  try {
    const existing = localStorage.getItem(key);
    if (existing) return existing;
    const created = `${view === "operateur" ? "p" : "u"}-${crypto.randomUUID().slice(0, 4)}`;
    localStorage.setItem(key, created);
    return created;
  } catch {
    return `${view === "operateur" ? "p" : "u"}-${Math.random().toString(16).slice(2, 6)}`;
  }
}

function randomCallsign(): string {
  const names = ["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf", "Hotel"];
  return names[Math.floor(Math.random() * names.length)] ?? "Alpha";
}

export function rememberNodeId(view: View, nodeId: string): void {
  try {
    localStorage.setItem(`${NODE_KEY}.${view}`, nodeId);
  } catch {
    return;
  }
}
