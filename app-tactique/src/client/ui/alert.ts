import type { AppStore } from "../state/appState.ts";

export class Alerter {
  private audio: AudioContext | null = null;
  private readonly knownTracks = new Set<string>();
  private tickTimer: ReturnType<typeof setTimeout> | null = null;

  constructor(private readonly store: AppStore, private readonly onAlert: (text: string) => void) {
    store.subscribe((state, previous) => {
      if (state.server === previous.server) return;
      for (const track of state.server?.tracks ?? []) {
        const isConfirmed = track.status === "confirmed" || (track.status === undefined && track.confirmedBy.length >= 2);
        if (!isConfirmed || this.knownTracks.has(track.trackId)) continue;
        this.knownTracks.add(track.trackId);
        this.alarm();
        onAlert(`Drone confirmé par ${track.confirmedBy.length} nœuds`);
      }
    });
  }

  unlock(): void {
    if (this.audio) {
      void this.audio.resume();
      return;
    }
    const Context = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!Context) return;
    this.audio = new Context();
    this.beep(880, 0.04, 0.01);
  }

  alarm(): void {
    if (navigator.userActivation?.hasBeenActive) navigator.vibrate?.([220, 90, 220, 90, 400]);
    if (!this.store.get().settings.isSoundOn) return;
    this.beep(1046, 0.16, 0.25);
    setTimeout(() => this.beep(784, 0.16, 0.25), 200);
    setTimeout(() => this.beep(1046, 0.3, 0.25), 400);
  }

  startSignalTicks(level: () => number | null): void {
    const loop = () => {
      const value = level();
      const isOn = this.store.get().settings.isSoundOn && value !== null;
      if (isOn && value !== null) this.beep(500 + value * 900, 0.03, 0.12);
      const delay = isOn && value !== null ? 900 - value * 780 : 600;
      this.tickTimer = setTimeout(loop, delay);
    };
    if (this.tickTimer) clearTimeout(this.tickTimer);
    loop();
  }

  private beep(frequency: number, durationS: number, gain: number): void {
    const audio = this.audio;
    if (!audio || audio.state !== "running") return;
    const oscillator = audio.createOscillator();
    const envelope = audio.createGain();
    oscillator.type = "square";
    oscillator.frequency.value = frequency;
    envelope.gain.setValueAtTime(gain, audio.currentTime);
    envelope.gain.exponentialRampToValueAtTime(0.0001, audio.currentTime + durationS);
    oscillator.connect(envelope).connect(audio.destination);
    oscillator.start();
    oscillator.stop(audio.currentTime + durationS + 0.02);
  }
}
