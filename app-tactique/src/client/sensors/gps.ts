import type { AppStore, PermissionLevel } from "../state/appState.ts";

const GPS_OPTIONS: PositionOptions = { enableHighAccuracy: true, maximumAge: 1000, timeout: 20_000 };

export class GpsWatcher {
  private watchId: number | null = null;

  constructor(private readonly store: AppStore) {}

  async watchPermission(): Promise<void> {
    if (!("geolocation" in navigator)) {
      this.setStatus("indisponible", "Pas de GPS dans ce navigateur");
      return;
    }
    try {
      const status = await navigator.permissions.query({ name: "geolocation" });
      const apply = () => this.setStatus(mapPermission(status.state), null);
      apply();
      status.addEventListener("change", apply);
      if (status.state === "granted") this.start();
    } catch {
      return;
    }
  }

  start(): void {
    if (!("geolocation" in navigator) || this.watchId !== null) return;
    if (!window.isSecureContext) {
      this.setStatus("indisponible", "Le GPS exige HTTPS ou localhost");
      return;
    }
    this.setStatus("demande", null);
    this.watchId = navigator.geolocation.watchPosition(
      (position) => {
        this.store.set({
          pose: {
            lat: position.coords.latitude,
            lon: position.coords.longitude,
            altM: position.coords.altitude,
            accM: position.coords.accuracy,
            t: position.timestamp,
          },
        });
        if (this.store.get().sensors.gps !== "accorde") this.setStatus("accorde", null);
      },
      (error) => {
        const isDenied = error.code === error.PERMISSION_DENIED;
        this.setStatus(isDenied ? "refuse" : "accorde", isDenied ? "Position refusée : autorise-la dans les réglages du navigateur" : `GPS : ${error.message}`);
        if (isDenied) this.stop();
      },
      GPS_OPTIONS,
    );
  }

  restart(): void {
    this.stop();
    this.start();
  }

  stop(): void {
    if (this.watchId !== null) navigator.geolocation.clearWatch(this.watchId);
    this.watchId = null;
  }

  private setStatus(gps: PermissionLevel, gpsError: string | null): void {
    const sensors = this.store.get().sensors;
    if (sensors.gps === gps && sensors.gpsError === gpsError) return;
    this.store.set({ sensors: { ...sensors, gps, gpsError } });
  }
}

function mapPermission(state: PermissionState): PermissionLevel {
  if (state === "granted") return "accorde";
  if (state === "denied") return "refuse";
  return "inconnu";
}
