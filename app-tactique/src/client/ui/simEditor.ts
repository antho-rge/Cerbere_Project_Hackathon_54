import type { Position } from "geojson";
import type { AgentClass, AntennaKind, EmissionKind, LatLon } from "../../shared/protocol.ts";
import type { SimPathsLayer } from "../map/simPathsLayer.ts";
import type { Connection } from "../net/connection.ts";
import type { AppStore } from "../state/appState.ts";
import { Store } from "../state/store.ts";

export type Tool =
  | { kind: "deplacer" }
  | { kind: "agent"; antenna: AntennaKind; sdr: "rtlsdr" | "hackrf" | "none"; agentClass?: AgentClass }
  | { kind: "drone"; emission: EmissionKind; altM: number }
  | { kind: "pilote"; emission: EmissionKind }
  | { kind: "trajectoire"; targetId: string; targetKind: "agent" | "emetteur"; points: Position[] };

export type EditorState = { tool: Tool; pathSpeedMs: number };

export class SimEditor {
  readonly state = new Store<EditorState>({ tool: { kind: "deplacer" }, pathSpeedMs: 10 });
  private paths: SimPathsLayer | null = null;

  constructor(private readonly store: AppStore, private readonly connection: Connection) {}

  attachPaths(paths: SimPathsLayer): void {
    this.paths = paths;
  }

  setTool(tool: Tool): void {
    this.state.set({ tool });
    this.paths?.setDraft(tool.kind === "trajectoire" ? tool.points : []);
  }

  handleMapClick(lat: number, lon: number): boolean {
    const tool = this.state.get().tool;
    switch (tool.kind) {
      case "deplacer":
        return false;
      case "agent":
        this.connection.control({ action: "addAgent", lat, lon, antenna: tool.antenna, sdr: tool.sdr, ...(tool.agentClass ? { agentClass: tool.agentClass } : {}) });
        return true;
      case "drone":
        this.connection.control({ action: "addEmitter", lat, lon, kind: "drone", emission: tool.emission, altM: tool.altM });
        return true;
      case "pilote":
        this.connection.control({ action: "addEmitter", lat, lon, kind: "pilot", emission: tool.emission, altM: 1.5 });
        return true;
      case "trajectoire": {
        const points = [...tool.points, [lon, lat]];
        this.setTool({ ...tool, points });
        return true;
      }
    }
  }

  finishPath(): void {
    const tool = this.state.get().tool;
    if (tool.kind !== "trajectoire" || tool.points.length < 2) {
      this.setTool({ kind: "deplacer" });
      return;
    }
    const path: LatLon[] = tool.points.map(([lon, lat]) => ({ lat: lat!, lon: lon! }));
    if (tool.targetKind === "agent") this.connection.control({ action: "setAgentPath", nodeId: tool.targetId, path });
    else this.connection.control({ action: "setEmitterPath", emitterId: tool.targetId, path, speedMs: this.state.get().pathSpeedMs });
    this.setTool({ kind: "deplacer" });
  }

  isEditing(): boolean {
    return this.store.get().settings.view === "commandement";
  }
}
