import type { StateMessage } from "../../shared/protocol.ts";
import type { StateFilter } from "../net/router.ts";
import { enrichState } from "./announcedDemo.ts";
import { enrichRegistry } from "./registryDemo.ts";
import { enrichAnalysis, installDemoRoutes } from "./analysisDemo.ts";

const FILTERS: Record<string, StateFilter> = { annonces: enrichState, registre: enrichRegistry, analyse: enrichAnalysis };

export function demoFilter(param: string | null): StateFilter | undefined {
  const chosen = (param ?? "")
    .split(",")
    .map((name) => FILTERS[name.trim()])
    .filter((filter): filter is StateFilter => filter !== undefined);
  if (chosen.length === 0) return undefined;
  if (chosen.includes(enrichAnalysis)) installDemoRoutes();
  return (state: StateMessage) => chosen.reduce((current, filter) => filter(current), state);
}
