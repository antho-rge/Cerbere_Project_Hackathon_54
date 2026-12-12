import type { AimAxis } from "../../shared/protocol.ts";

export type Vec3 = [number, number, number];
export type Matrix3 = [Vec3, Vec3, Vec3];
export type Quaternion = [number, number, number, number];

export type AimReading = {
  aimAzimuthDeg: number;
  aimElevationDeg: number;
  topHeadingDeg: number;
  rollDeg: number;
  isAzimuthFromFallback: boolean;
};

const DEG = Math.PI / 180;
const DEGENERATE_HORIZONTAL_NORM = 0.2;

export function matrixFromEuler(alphaDeg: number, betaDeg: number, gammaDeg: number): Matrix3 {
  const a = alphaDeg * DEG;
  const b = betaDeg * DEG;
  const g = gammaDeg * DEG;
  const cA = Math.cos(a);
  const sA = Math.sin(a);
  const cB = Math.cos(b);
  const sB = Math.sin(b);
  const cG = Math.cos(g);
  const sG = Math.sin(g);
  return [
    [cA * cG - sA * sB * sG, -sA * cB, cA * sG + sA * sB * cG],
    [sA * cG + cA * sB * sG, cA * cB, sA * sG - cA * sB * cG],
    [-cB * sG, sB, cB * cG],
  ];
}

export function matrixFromQuaternion([x, y, z, w]: Quaternion): Matrix3 {
  return [
    [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
    [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
    [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
  ];
}

export function quaternionFromEuler(alphaDeg: number, betaDeg: number, gammaDeg: number): Quaternion {
  const halfA = (alphaDeg * DEG) / 2;
  const halfB = (betaDeg * DEG) / 2;
  const halfG = (gammaDeg * DEG) / 2;
  const qz: Quaternion = [0, 0, Math.sin(halfA), Math.cos(halfA)];
  const qx: Quaternion = [Math.sin(halfB), 0, 0, Math.cos(halfB)];
  const qy: Quaternion = [0, Math.sin(halfG), 0, Math.cos(halfG)];
  return multiplyQuaternions(multiplyQuaternions(qz, qx), qy);
}

export function multiplyQuaternions([ax, ay, az, aw]: Quaternion, [bx, by, bz, bw]: Quaternion): Quaternion {
  return [
    aw * bx + ax * bw + ay * bz - az * by,
    aw * by - ax * bz + ay * bw + az * bx,
    aw * bz + ax * by - ay * bx + az * bw,
    aw * bw - ax * bx - ay * by - az * bz,
  ];
}

export function rotate(matrix: Matrix3, vector: Vec3): Vec3 {
  return [
    matrix[0][0] * vector[0] + matrix[0][1] * vector[1] + matrix[0][2] * vector[2],
    matrix[1][0] * vector[0] + matrix[1][1] * vector[1] + matrix[1][2] * vector[2],
    matrix[2][0] * vector[0] + matrix[2][1] * vector[1] + matrix[2][2] * vector[2],
  ];
}

export function aimVector(axis: AimAxis): Vec3 {
  return axis === "top" ? [0, 1, 0] : [0, 0, -1];
}

function fallbackVector(axis: AimAxis): Vec3 {
  return axis === "top" ? [0, 0, -1] : [0, 1, 0];
}

function horizontalNorm([east, north]: Vec3): number {
  return Math.hypot(east, north);
}

export function azimuthOfEnu([east, north]: Vec3): number {
  return normalize360(Math.atan2(east, north) / DEG);
}

export function elevationOfEnu([, , up]: Vec3): number {
  return Math.asin(Math.max(-1, Math.min(1, up))) / DEG;
}

export function readAim(matrix: Matrix3, axis: AimAxis): AimReading {
  const aim = rotate(matrix, aimVector(axis));
  const fallback = rotate(matrix, fallbackVector(axis));
  const top = rotate(matrix, [0, 1, 0]);
  const back = rotate(matrix, [0, 0, -1]);
  const isAimDegenerate = horizontalNorm(aim) < DEGENERATE_HORIZONTAL_NORM;
  const aimAzimuthDeg = isAimDegenerate ? azimuthOfEnu(fallback) : azimuthOfEnu(aim);
  const topHeadingDeg = horizontalNorm(top) < DEGENERATE_HORIZONTAL_NORM ? azimuthOfEnu(back) : azimuthOfEnu(top);
  const right = rotate(matrix, [1, 0, 0]);
  return {
    aimAzimuthDeg,
    aimElevationDeg: elevationOfEnu(aim),
    topHeadingDeg,
    rollDeg: elevationOfEnu(right),
    isAzimuthFromFallback: isAimDegenerate,
  };
}

export function alphaFromCompassHeading(compassHeadingDeg: number): number {
  return normalize360(360 - compassHeadingDeg);
}

export function applyDeclination(magneticDeg: number, declinationDeg: number): number {
  return normalize360(magneticDeg + declinationDeg);
}

export function normalize360(value: number): number {
  const wrapped = value % 360;
  return wrapped < 0 ? wrapped + 360 : wrapped;
}
