import type { AppStore } from "../state/appState.ts";

export class ScreenWakeLock {
  private sentinel: WakeLockSentinel | null = null;
  private isWanted = false;

  constructor(private readonly store: AppStore) {
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible" && this.isWanted) void this.acquire();
    });
  }

  async enable(): Promise<void> {
    this.isWanted = true;
    await this.acquire();
  }

  private async acquire(): Promise<void> {
    if (!("wakeLock" in navigator)) {
      this.setState("indisponible");
      return;
    }
    try {
      this.sentinel = await navigator.wakeLock.request("screen");
      this.setState("actif");
      this.sentinel.addEventListener("release", () => this.setState("inactif"));
    } catch {
      this.setState("inactif");
    }
  }

  private setState(wakeLock: "actif" | "inactif" | "indisponible"): void {
    const sensors = this.store.get().sensors;
    if (sensors.wakeLock !== wakeLock) this.store.set({ sensors: { ...sensors, wakeLock } });
  }
}
