import type { AgentClass } from "../../shared/protocol.ts";
import type { View } from "./appState.ts";

export type AgentChoice = "phone-wifi" | "pc-wifi" | "sdr-wide" | "ui" | "pose";

export type Registration = {
  choice: AgentChoice;
  pcNodeId: string | null;
  phoneNodeId: string | null;
};

export const CHOICES: readonly AgentChoice[] = ["phone-wifi", "pc-wifi", "sdr-wide", "ui", "pose"];

const STORAGE_KEY = "app-tactique.agent";
const PARAM_ALIASES: Record<string, AgentChoice> = {
  telephone: "phone-wifi",
  "pc-wifi": "pc-wifi",
  sdr: "sdr-wide",
  "sdr-wide": "sdr-wide",
  ecran: "ui",
  ui: "ui",
  pose: "pose",
  "phone-wifi": "phone-wifi",
};

export function isPcChoice(choice: AgentChoice): choice is "pc-wifi" | "sdr-wide" {
  return choice === "pc-wifi" || choice === "sdr-wide";
}

export function choiceFromParam(value: string | null): AgentChoice | null {
  return value ? PARAM_ALIASES[value] ?? null : null;
}

export function loadRegistration(): Registration | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<Registration>;
    if (!parsed.choice || !CHOICES.includes(parsed.choice)) return null;
    return { choice: parsed.choice, pcNodeId: parsed.pcNodeId ?? null, phoneNodeId: parsed.phoneNodeId ?? null };
  } catch {
    return null;
  }
}

export function saveRegistration(registration: Registration): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(registration));
  } catch {
    return;
  }
}

export function forgetRegistration(): void {
  try {
    localStorage.removeItem(STORAGE_KEY);
  } catch {
    return;
  }
}

export function shortId(prefix: string, random: () => number = Math.random): string {
  return `${prefix}-${Math.floor(random() * 0x10000).toString(16).padStart(4, "0")}`;
}

export function buildRegistration(choice: AgentChoice, selfNodeId: string, isPhoneScreen: boolean, previous: Registration | null): Registration {
  if (!isPcChoice(choice)) return { choice, pcNodeId: null, phoneNodeId: choice === "pose" ? selfNodeId : null };
  const prefix = choice === "pc-wifi" ? "pc" : "sdr";
  const keepsPc = previous?.choice === choice && previous.pcNodeId !== null;
  return {
    choice,
    pcNodeId: keepsPc ? previous.pcNodeId : shortId(prefix),
    phoneNodeId: isPhoneScreen ? selfNodeId : previous?.phoneNodeId ?? shortId("p"),
  };
}

export function viewFor(choice: AgentChoice, isPhoneScreen: boolean): View {
  if (choice === "phone-wifi" || choice === "pose") return "operateur";
  if (choice === "ui") return "commandement";
  return isPhoneScreen ? "operateur" : "commandement";
}

export function helloClassFor(choice: AgentChoice, view: View): AgentClass | undefined {
  if (choice === "phone-wifi") return "phone-wifi";
  if (view === "commandement") return "ui";
  return undefined;
}
