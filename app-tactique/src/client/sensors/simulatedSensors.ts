import { destination } from "../../shared/geo.ts";
import type { AppStore } from "../state/appState.ts";
import type { OrientationTracker } from "./orientationSource.ts";

const START = { lat: 48.6905, lon: 6.1812 };

export function startSimulatedSensors(store: AppStore, orientation: OrientationTracker): void {
  let step = 0;
  const sensors = store.get().sensors;
  store.set({ sensors: { ...sensors, gps: "accorde", wakeLock: "indisponible" } });
  setInterval(() => {
    step += 1;
    const walk = destination(START.lat, START.lon, 60, (step % 600) * 0.4);
    store.set({ pose: { lat: walk.lat, lon: walk.lon, altM: 214, accM: 5 + Math.abs(Math.sin(step / 30)) * 4, t: Date.now() } });
  }, 500);
  setInterval(() => {
    const t = performance.now() / 1000;
    orientation.feedSimulated((360 - (40 + 35 * Math.sin(t / 6))) % 360, 6 + 4 * Math.sin(t / 2), 2 * Math.sin(t / 3));
  }, 50);
}
