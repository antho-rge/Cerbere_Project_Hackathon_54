import { bearingDeg, distanceM, signedAngleDiffDeg } from "./geo.ts";
import type { CameraPost } from "./protocol.ts";

export type CameraMeasure = { distanceM: number; offAxisDeg: number };

type Aim = Pick<CameraPost, "lat" | "lon" | "headingDeg">;
type Field = Pick<CameraPost, "hfovDeg" | "rangeM">;

export function measureFromCamera(camera: Aim, lat: number, lon: number): CameraMeasure | null {
  if (camera.headingDeg === null) return null;
  const distance = distanceM(camera.lat, camera.lon, lat, lon);
  const offAxis = distance < 0.01 ? 0 : signedAngleDiffDeg(bearingDeg(camera.lat, camera.lon, lat, lon), camera.headingDeg);
  return { distanceM: distance, offAxisDeg: offAxis };
}

export function isInField(camera: Field, measure: CameraMeasure | null): boolean {
  return measure !== null && measure.distanceM <= camera.rangeM && Math.abs(measure.offAxisDeg) <= camera.hfovDeg / 2;
}

export function describeOffAxis(offAxisDeg: number): string {
  const rounded = Math.round(offAxisDeg);
  if (rounded === 0) return "dans l'axe";
  return `${Math.abs(rounded)}° à ${rounded < 0 ? "gauche" : "droite"} de l'axe`;
}
