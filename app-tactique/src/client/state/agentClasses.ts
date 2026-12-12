import type { AgentClass, NodeState, RadioKind } from "../../shared/protocol.ts";

export type FieldClass = Exclude<AgentClass, "ui">;

export const CLASS_ORDER: readonly FieldClass[] = ["sdr-wide", "pc-wifi", "phone-wifi", "sdr-narrow"];

export const CLASS_LABELS: Record<AgentClass, string> = {
  "phone-wifi": "Téléphone seul",
  "pc-wifi": "PC avec carte Wi-Fi",
  "sdr-wide": "PC avec HackRF ou RSA306B",
  "sdr-narrow": "RTL-SDR (en retrait)",
  ui: "Écran de carte",
};

export const POSE_ONLY_LABEL = "Téléphone de position";

const RADIO_LABELS: Record<RadioKind, string> = {
  wifi: "Wi-Fi",
  "wifi-monitor": "Wi-Fi moniteur",
  ble: "Bluetooth",
  sdr: "SDR",
};

const DEFAULT_RADIOS: Record<AgentClass, RadioKind[]> = {
  "phone-wifi": ["wifi", "ble"],
  "pc-wifi": ["wifi"],
  "sdr-wide": ["sdr"],
  "sdr-narrow": ["sdr"],
  ui: [],
};

const DEFAULT_REMOTE_ID: Record<AgentClass, boolean> = {
  "phone-wifi": true,
  "pc-wifi": true,
  "sdr-wide": false,
  "sdr-narrow": false,
  ui: false,
};

type Band = { label: string; hz: number; isRetired: boolean };

const BANDS: readonly Band[] = [
  { label: "868 MHz", hz: 868e6, isRetired: true },
  { label: "2,4 GHz", hz: 2.44e9, isRetired: false },
  { label: "5,8 GHz", hz: 5.8e9, isRetired: false },
];

const WIFI_BANDS = ["2,4 GHz", "5,8 GHz"];

export function classOf(node: NodeState): AgentClass | null {
  if (node.agentClass) return node.agentClass;
  if (node.kind === "ui") return "ui";
  const caps = node.caps;
  if (!caps) return null;
  const isRadioOnly = (caps.radios !== undefined && !caps.radios.includes("sdr")) || caps.sdr === "none";
  if (isRadioOnly) return node.kind === "phone" ? "phone-wifi" : "pc-wifi";
  if ((caps.fMaxHz ?? 0) > 2e9) return "sdr-wide";
  if (caps.sdr || caps.fMaxHz || caps.radios) return "sdr-narrow";
  return null;
}

export type Capture = {
  radios: string[];
  bands: string[];
  hasRemoteId: boolean;
  isAssumed: boolean;
};

export function captureOf(node: NodeState, agentClass: AgentClass | null): Capture {
  const caps = node.caps;
  const fallback = agentClass ?? "ui";
  const radios = caps?.radios ?? DEFAULT_RADIOS[fallback];
  const isWifiOnly = radios.length > 0 && !radios.includes("sdr");
  const bands = caps?.fMinHz !== undefined && caps.fMaxHz !== undefined && !isWifiOnly
    ? BANDS.filter((band) => band.hz >= caps.fMinHz! && band.hz <= caps.fMaxHz!).map((band) => band.label)
    : isWifiOnly
      ? WIFI_BANDS
      : defaultBands(fallback);
  return {
    radios: radios.map((radio) => RADIO_LABELS[radio]),
    bands,
    hasRemoteId: caps?.remoteId ?? DEFAULT_REMOTE_ID[fallback],
    isAssumed: caps?.radios === undefined && caps?.remoteId === undefined,
  };
}

function defaultBands(agentClass: AgentClass): string[] {
  if (agentClass === "sdr-narrow") return ["868 MHz"];
  if (agentClass === "ui") return [];
  return WIFI_BANDS;
}

export function isRetiredClass(agentClass: AgentClass | null): boolean {
  return agentClass === "sdr-narrow";
}
