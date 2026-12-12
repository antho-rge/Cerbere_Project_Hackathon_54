export type SheetId = "carte" | "drones" | "agents" | "taches" | "ecoute" | "journal";
export type MapPanelId = "pistes" | "annonces" | "spectre" | "journal" | "simulation";

export const SHEETS: readonly { id: SheetId; text: string }[] = [
  { id: "carte", text: "Carte" },
  { id: "drones", text: "Drones" },
  { id: "agents", text: "Agents" },
  { id: "taches", text: "Tâches" },
  { id: "ecoute", text: "Écoute" },
  { id: "journal", text: "Journal" },
];

export const MAP_PANELS: readonly { id: MapPanelId; text: string }[] = [
  { id: "pistes", text: "Pistes" },
  { id: "annonces", text: "Annonces" },
  { id: "spectre", text: "Spectre" },
  { id: "journal", text: "Journal" },
  { id: "simulation", text: "Simulation" },
];

const LEGACY_SHEETS: Record<string, SheetId> = { noeuds: "agents" };

export type Navigation = { sheet: SheetId; panel: MapPanelId };

function isSheet(value: string | null): value is SheetId {
  return SHEETS.some((sheet) => sheet.id === value);
}

function isPanel(value: string | null): value is MapPanelId {
  return MAP_PANELS.some((panel) => panel.id === value);
}

export function navigationFrom(params: URLSearchParams, fallback: Partial<Navigation> = {}): Navigation {
  const tab = params.get("onglet");
  const panelParam = params.get("panneau");
  const panel = isPanel(panelParam) ? panelParam : isPanel(tab) ? tab : fallback.panel ?? "pistes";
  if (isSheet(tab)) return { sheet: tab, panel };
  if (tab && LEGACY_SHEETS[tab]) return { sheet: LEGACY_SHEETS[tab], panel };
  if (isPanel(tab)) return { sheet: "carte", panel };
  return { sheet: fallback.sheet ?? "carte", panel };
}

export function navigationUrl(href: string, navigation: Navigation): string {
  const url = new URL(href);
  url.searchParams.set("onglet", navigation.sheet);
  if (navigation.sheet === "carte") url.searchParams.set("panneau", navigation.panel);
  else url.searchParams.delete("panneau");
  return url.toString();
}

export function neighbourIndex(current: number, count: number, key: string): number | null {
  if (key === "ArrowRight" || key === "ArrowDown") return (current + 1) % count;
  if (key === "ArrowLeft" || key === "ArrowUp") return (current - 1 + count) % count;
  if (key === "Home") return 0;
  if (key === "End") return count - 1;
  return null;
}
