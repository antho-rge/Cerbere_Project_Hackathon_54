import type { AgentClass } from "../../shared/protocol.ts";

export type SdrModel = "rtlsdr" | "hackrf" | "rsa306b" | "none";

export type SdrSpec = { label: string; fMinHz: number; fMaxHz: number; maxRateHz: number; binCount: number; iq: boolean };

export const SDR_SPECS: Record<SdrModel, SdrSpec> = {
  rtlsdr: { label: "RTL-SDR", fMinHz: 24_000_000, fMaxHz: 1_750_000_000, maxRateHz: 2_400_000, binCount: 256, iq: true },
  hackrf: { label: "HackRF One", fMinHz: 1_000_000, fMaxHz: 6_000_000_000, maxRateHz: 20_000_000, binCount: 256, iq: true },
  none: { label: "Carte Wi-Fi", fMinHz: 2_400_000_000, fMaxHz: 5_900_000_000, maxRateHz: 20_000_000, binCount: 0, iq: false },
  rsa306b: { label: "RSA306B", fMinHz: 9_000, fMaxHz: 6_200_000_000, maxRateHz: 40_000_000, binCount: 256, iq: true },
};

export type SimAgentClass = Exclude<AgentClass, "ui">;

export type Equipment = { sdr: SdrModel; agentClass: SimAgentClass };

export function resolveEquipment(sdr: SdrModel, agentClass?: AgentClass): Equipment {
  if (agentClass === "phone-wifi" || agentClass === "pc-wifi") return { sdr: "none", agentClass };
  if (agentClass === "sdr-wide") return { sdr: sdr === "rsa306b" ? "rsa306b" : "hackrf", agentClass };
  if (agentClass === "sdr-narrow") return { sdr: "rtlsdr", agentClass };
  if (sdr === "none") return { sdr, agentClass: "phone-wifi" };
  return { sdr, agentClass: sdr === "rtlsdr" ? "sdr-narrow" : "sdr-wide" };
}
