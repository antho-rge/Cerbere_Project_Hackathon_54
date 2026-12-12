import type { Connection } from "../net/connection.ts";
import type { AppStore } from "../state/appState.ts";

const MIN_INTERVAL_MS = 250;
const HEARTBEAT_MS = 2000;
const HEADING_STEP_DEG = 1.5;

export class PoseSender {
  private lastSentAt = 0;
  private lastHeading: number | null = null;

  constructor(private readonly store: AppStore, private readonly connection: Connection) {
    store.subscribe((state, previous) => {
      if (state.pose !== previous.pose || state.aim !== previous.aim) this.maybeSend(false);
    });
    setInterval(() => this.maybeSend(true), HEARTBEAT_MS);
  }

  private maybeSend(isHeartbeat: boolean): void {
    const state = this.store.get();
    const pose = state.pose;
    if (!pose || state.connection !== "ouvert") return;
    const now = Date.now();
    const aim = state.aim;
    const headingMoved = aim && (this.lastHeading === null || Math.abs(((aim.aimAzimuthDeg - this.lastHeading + 540) % 360) - 180) > HEADING_STEP_DEG);
    if (!isHeartbeat && now - this.lastSentAt < MIN_INTERVAL_MS) return;
    if (!isHeartbeat && !headingMoved && now - this.lastSentAt < HEARTBEAT_MS / 2 && state.pose === pose) return;
    this.lastSentAt = now;
    this.lastHeading = aim?.aimAzimuthDeg ?? null;
    this.connection.send({
      type: "pose",
      nodeId: state.selfNodeId,
      t: this.connection.serverNow(),
      lat: pose.lat,
      lon: pose.lon,
      altM: pose.altM ?? undefined,
      accM: pose.accM ?? undefined,
      headingDeg: aim ? round1(aim.topHeadingDeg) : undefined,
      pitchDeg: aim ? round1(aim.aimElevationDeg) : undefined,
      rollDeg: aim ? round1(aim.rollDeg) : undefined,
      headingAccDeg: aim ? round1(aim.spreadDeg) : undefined,
      aimAxis: state.settings.aimAxis,
      aimAzimuthDeg: aim ? round1(aim.aimAzimuthDeg) : undefined,
    });
  }
}

function round1(value: number): number {
  return Math.round(value * 10) / 10;
}
