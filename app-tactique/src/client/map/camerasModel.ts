import type { Feature } from "geojson";
import type { CameraPost } from "../../shared/protocol.ts";
import { arcLine, feature, rayLine, wedgePolygon } from "./geometry.ts";

export type CameraLook = { isActive: boolean; isSelected: boolean };

export function cameraFeatures(camera: CameraPost, look: CameraLook): Feature[] {
  if (camera.headingDeg === null) return [];
  const { lat, lon, headingDeg, rangeM } = camera;
  const halfWidthDeg = camera.hfovDeg / 2;
  const props = { cameraId: camera.cameraId, ...look };
  return [
    feature(wedgePolygon(lat, lon, headingDeg, halfWidthDeg, rangeM), { role: "champ", ...props }),
    feature(rayLine(lat, lon, headingDeg - halfWidthDeg, rangeM), { role: "bord", ...props }),
    feature(rayLine(lat, lon, headingDeg + halfWidthDeg, rangeM), { role: "bord", ...props }),
    feature(arcLine(lat, lon, rangeM, headingDeg, halfWidthDeg), { role: "arc", ...props }),
    feature(rayLine(lat, lon, headingDeg, rangeM), { role: "axe", ...props }),
  ];
}
