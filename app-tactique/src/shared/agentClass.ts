import { AGENT_CLASSES, type AgentClass, type Caps, type HelloMessage } from "./protocol.ts";

const WIDE_SDR_MIN_FMAX_HZ = 2_000_000_000;

export function isAgentClass(value: unknown): value is AgentClass {
  return typeof value === "string" && (AGENT_CLASSES as readonly string[]).includes(value);
}

export function deduceAgentClass(hello: Pick<HelloMessage, "kind" | "caps" | "agentClass">): AgentClass | null {
  if (isAgentClass(hello.agentClass)) return hello.agentClass;
  if (hello.kind === "ui") return "ui";
  const caps: Caps = hello.caps ?? {};
  if (hasNoSdr(caps)) return hello.kind === "phone" ? "phone-wifi" : "pc-wifi";
  if (hello.kind === "phone") return null;
  if ((caps.fMaxHz ?? 0) > WIDE_SDR_MIN_FMAX_HZ) return "sdr-wide";
  return "sdr-narrow";
}

function hasNoSdr(caps: Caps): boolean {
  if (caps.sdr === "none") return true;
  return Array.isArray(caps.radios) && caps.radios.length > 0 && !caps.radios.includes("sdr");
}

export function isWifiClass(agentClass: AgentClass | null): boolean {
  return agentClass === "phone-wifi" || agentClass === "pc-wifi";
}

export function isSdrClass(agentClass: AgentClass | null): boolean {
  return agentClass === "sdr-wide" || agentClass === "sdr-narrow";
}

export function acceptsRadioTasks(agentClass: AgentClass | null): boolean {
  return isSdrClass(agentClass) || agentClass === "pc-wifi";
}
