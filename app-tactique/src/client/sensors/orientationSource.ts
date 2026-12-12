import type { AppStore, OrientationSource, PermissionLevel } from "../state/appState.ts";
import { declinationAt } from "./declination.ts";
import { alphaFromCompassHeading, applyDeclination, matrixFromEuler, matrixFromQuaternion, normalize360, readAim, type Matrix3, type Quaternion } from "./orientationMath.ts";
import { AngleSmoother, ScalarSmoother, smoothingWeight } from "./smoothing.ts";

const PUBLISH_INTERVAL_MS = 66;
const NANCY = { lat: 48.6921, lon: 6.1844 };

type OrientationSensorLike = EventTarget & { quaternion: number[] | null; start(): void; stop(): void };
type OrientationSensorConstructor = new (options: { frequency: number; referenceFrame?: "device" | "screen" }) => OrientationSensorLike;
type IosOrientationEvent = DeviceOrientationEvent & { webkitCompassHeading?: number; webkitCompassAccuracy?: number };
type IosPermissionApi = { requestPermission?: () => Promise<"granted" | "denied"> };

export class OrientationTracker {
  private azimuth = new AngleSmoother(0.25);
  private topHeading = new AngleSmoother(0.25);
  private elevation = new ScalarSmoother(0.25);
  private roll = new ScalarSmoother(0.25);
  private lastPublish = 0;
  private headingAccuracyDeg: number | null = null;
  private sensor: OrientationSensorLike | null = null;
  private hasAbsoluteEvents = false;

  constructor(private readonly store: AppStore) {
    this.applySmoothing();
    store.select((state) => state.settings.smoothing, () => this.applySmoothing());
  }

  needsUserGesture(): boolean {
    return typeof (DeviceOrientationEvent as unknown as IosPermissionApi).requestPermission === "function";
  }

  headingAccuracy(): number | null {
    return this.headingAccuracyDeg;
  }

  async start(): Promise<void> {
    if (this.store.get().sensors.orientationSource !== "aucune") return;
    const iosApi = DeviceOrientationEvent as unknown as IosPermissionApi;
    if (typeof iosApi.requestPermission === "function") {
      this.setStatus("demande", "aucune");
      try {
        const answer = await iosApi.requestPermission();
        if (answer !== "granted") {
          this.setStatus("refuse", "aucune");
          return;
        }
      } catch {
        this.setStatus("refuse", "aucune");
        return;
      }
      window.addEventListener("deviceorientation", (event) => this.handleIos(event as IosOrientationEvent));
      this.setStatus("accorde", "ios-compass");
      return;
    }
    if (await this.tryAbsoluteSensor()) return;
    const target: Window = window;
    if ("ondeviceorientationabsolute" in target) {
      window.addEventListener("deviceorientationabsolute", (event) => this.handleAbsoluteEvent(event as DeviceOrientationEvent));
      this.setStatus("accorde", "deviceorientationabsolute");
      return;
    }
    if (typeof DeviceOrientationEvent !== "undefined") {
      window.addEventListener("deviceorientation", (event) => {
        if (event.absolute) this.handleAbsoluteEvent(event);
      });
      setTimeout(() => {
        if (!this.hasAbsoluteEvents) this.setStatus("indisponible", "aucune");
      }, 2500);
      this.setStatus("demande", "deviceorientationabsolute");
      return;
    }
    this.setStatus("indisponible", "aucune");
  }

  feedSimulated(alphaDeg: number, betaDeg: number, gammaDeg: number): void {
    if (this.store.get().sensors.orientationSource !== "simulee") this.setStatus("accorde", "simulee");
    this.process(matrixFromEuler(alphaDeg, betaDeg, gammaDeg), 6);
  }

  private async tryAbsoluteSensor(): Promise<boolean> {
    const Sensor = (window as unknown as { AbsoluteOrientationSensor?: OrientationSensorConstructor }).AbsoluteOrientationSensor;
    if (!Sensor) return false;
    try {
      const results = await Promise.all(
        (["accelerometer", "gyroscope", "magnetometer"] as const).map((name) => navigator.permissions.query({ name: name as PermissionName }).catch(() => null)),
      );
      if (results.some((result) => result?.state === "denied")) return false;
      const sensor = new Sensor({ frequency: 30, referenceFrame: "device" });
      return await new Promise<boolean>((resolve) => {
        const timer = setTimeout(() => resolve(false), 1500);
        sensor.addEventListener("reading", () => {
          const quaternion = sensor.quaternion;
          if (!quaternion || quaternion.length < 4) return;
          if (this.sensor !== sensor) {
            clearTimeout(timer);
            this.sensor = sensor;
            this.setStatus("accorde", "absolute-sensor");
            resolve(true);
          }
          this.process(matrixFromQuaternion(quaternion as Quaternion), null);
        });
        sensor.addEventListener("error", () => {
          clearTimeout(timer);
          resolve(false);
        });
        sensor.start();
      });
    } catch {
      return false;
    }
  }

  private handleAbsoluteEvent(event: DeviceOrientationEvent): void {
    if (event.alpha === null || event.beta === null || event.gamma === null) return;
    if (!this.hasAbsoluteEvents) {
      this.hasAbsoluteEvents = true;
      if (this.store.get().sensors.orientation !== "accorde") this.setStatus("accorde", "deviceorientationabsolute");
    }
    this.process(matrixFromEuler(event.alpha, event.beta, event.gamma), null);
  }

  private handleIos(event: IosOrientationEvent): void {
    if (event.webkitCompassHeading === undefined || event.beta === null || event.gamma === null) return;
    const accuracy = event.webkitCompassAccuracy;
    this.process(matrixFromEuler(alphaFromCompassHeading(event.webkitCompassHeading), event.beta, event.gamma), accuracy !== undefined && accuracy >= 0 ? accuracy : null);
  }

  private process(matrix: Matrix3, accuracyDeg: number | null): void {
    const state = this.store.get();
    const reading = readAim(matrix, state.settings.aimAxis);
    const pose = state.pose ?? NANCY;
    const declinationDeg = declinationAt(pose.lat, pose.lon);
    const correction = declinationDeg + state.settings.headingOffsetDeg;
    const aimAzimuthDeg = this.azimuth.push(applyDeclination(reading.aimAzimuthDeg, correction));
    const topHeadingDeg = this.topHeading.push(applyDeclination(reading.topHeadingDeg, correction));
    const aimElevationDeg = this.elevation.push(reading.aimElevationDeg);
    const rollDeg = this.roll.push(reading.rollDeg);
    this.headingAccuracyDeg = accuracyDeg;
    const now = performance.now();
    if (now - this.lastPublish < PUBLISH_INTERVAL_MS) return;
    this.lastPublish = now;
    this.store.set({
      aim: {
        aimAzimuthDeg: normalize360(aimAzimuthDeg),
        aimElevationDeg,
        topHeadingDeg,
        rollDeg,
        spreadDeg: Math.max(accuracyDeg ?? 0, this.azimuth.spreadDeg()),
        declinationDeg,
        t: Date.now(),
      },
    });
  }

  private applySmoothing(): void {
    const weight = smoothingWeight(this.store.get().settings.smoothing);
    this.azimuth = new AngleSmoother(weight);
    this.topHeading = new AngleSmoother(weight);
    this.elevation = new ScalarSmoother(weight);
    this.roll = new ScalarSmoother(weight);
  }

  private setStatus(orientation: PermissionLevel, orientationSource: OrientationSource): void {
    const sensors = this.store.get().sensors;
    this.store.set({ sensors: { ...sensors, orientation, orientationSource } });
  }
}
