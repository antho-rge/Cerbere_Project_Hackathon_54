import { emitterQueryParams, wifiChannel, type DroneReason, type HeardEmitter, type ObservationsSummary } from "../../shared/observations.ts";

export type ListeningFilter = "tout" | "wifi" | "ble" | "drones";

export const LISTENING_FILTERS: readonly { value: ListeningFilter; text: string }[] = [
  { value: "tout", text: "Tout" },
  { value: "wifi", text: "Wi-Fi" },
  { value: "ble", text: "Bluetooth" },
  { value: "drones", text: "Drones seulement" },
];

export const LISTENING_POLL_MS = 4_000;
export const LISTENING_LIMIT = 500;

const DRONE_REASONS: Record<DroneReason, string> = {
  agent: "drone, signalé par l'agent",
  "remote-id": "drone, Remote ID",
  reseau: "drone, nom de réseau connu",
  "prefixe-mac": "drone, constructeur de drones",
};

export function listeningQuery(filter: ListeningFilter, text: string, limit = LISTENING_LIMIT): string {
  const kind = filter === "wifi" || filter === "ble" ? filter : null;
  return emitterQueryParams({ kind, isDroneOnly: filter === "drones", text, limit }).toString();
}

export function listeningPath(base: string, filter: ListeningFilter, text: string, limit?: number): string {
  const query = listeningQuery(filter, text, limit);
  return query ? `${base}?${query}` : base;
}

export function plural(count: number, singular: string, pluralForm = `${singular}s`): string {
  return `${count} ${count > 1 ? pluralForm : singular}`;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} o`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} ko`;
  return `${(bytes / 1024 / 1024).toFixed(1).replace(".", ",")} Mo`;
}

export function summaryText(summary: ObservationsSummary): string {
  const parts = [
    plural(summary.wifi, "réseau Wi-Fi", "réseaux Wi-Fi"),
    plural(summary.ble, "émetteur Bluetooth", "émetteurs Bluetooth"),
    `${plural(summary.drones, "reconnu", "reconnus")} comme drone${summary.drones > 1 ? "s" : ""}`,
    `journal du jour ${formatBytes(summary.journal.bytes)}${summary.journal.isFull ? ", plein" : ""}`,
  ];
  return parts.join(", ");
}

export function emitterTitle(emitter: HeardEmitter): string {
  if (emitter.name) return emitter.name;
  return emitter.kind === "wifi" ? "réseau masqué" : "sans nom";
}

export function vendorText(emitter: HeardEmitter): string | null {
  if (!emitter.vendor) return null;
  return emitter.model ? `${emitter.vendor} ${emitter.model}` : emitter.vendor;
}

export function radioText(emitter: HeardEmitter): string {
  if (emitter.kind === "ble") return emitter.isLongRange ? "Bluetooth longue portée" : "Bluetooth";
  const channel = wifiChannel(emitter.freqHz);
  const ghz = emitter.freqHz === null ? null : `${(emitter.freqHz / 1e9).toFixed(3).replace(".", ",")} GHz`;
  const width = emitter.bwHz ? `${Math.round(emitter.bwHz / 1e6)} MHz` : null;
  return [channel === null ? null : `canal ${channel}`, ghz, width].filter(Boolean).join(", ") || "fréquence inconnue";
}

export function detailText(emitter: HeardEmitter): string {
  if (emitter.kind === "wifi") return emitter.security ?? "sécurité inconnue";
  const services = emitter.serviceUuids.length > 0 ? `services ${emitter.serviceUuids.join(" ")}` : null;
  const companies = emitter.manufacturerIds.length > 0 ? `sociétés ${emitter.manufacturerIds.map(companyHex).join(" ")}` : null;
  return [services, companies].filter(Boolean).join(", ") || "aucun service annoncé";
}

export function companyHex(id: number): string {
  return `0x${id.toString(16).toUpperCase().padStart(4, "0")}`;
}

export function droneText(emitter: HeardEmitter): string | null {
  return emitter.isDrone && emitter.droneReason ? DRONE_REASONS[emitter.droneReason] : emitter.isDrone ? "drone" : null;
}

export function heardByText(emitter: HeardEmitter): string {
  return emitter.heardBy.map((item) => item.name || item.nodeId).join(", ") || "inconnu";
}

export function countText(emitter: HeardEmitter): string {
  const listens = plural(emitter.count, "écoute");
  return emitter.kind === "ble" && emitter.advertCount > emitter.count ? `${listens}, ${plural(emitter.advertCount, "annonce")}` : listens;
}

export function focusTarget(emitter: HeardEmitter): { lat: number; lon: number } | null {
  return emitter.bestAt ? { lat: emitter.bestAt.lat, lon: emitter.bestAt.lon } : null;
}

export function emptyText(filter: ListeningFilter, text: string, total: number): string {
  if (total === 0) return "Rien d'entendu depuis le démarrage du serveur. Les agents Wi-Fi et Bluetooth envoient ici tout ce qu'ils captent.";
  if (text.trim()) return `Aucun émetteur ne correspond à « ${text.trim()} ».`;
  return filter === "drones" ? "Aucun émetteur reconnu comme drone." : "Aucun émetteur de ce type.";
}
