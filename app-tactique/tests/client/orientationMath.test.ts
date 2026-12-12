import { describe, expect, test } from "bun:test";
import {
  alphaFromCompassHeading,
  applyDeclination,
  matrixFromEuler,
  matrixFromQuaternion,
  quaternionFromEuler,
  readAim,
} from "../../src/client/sensors/orientationMath.ts";
import { AngleSmoother } from "../../src/client/sensors/smoothing.ts";

function angleClose(actual: number, expected: number, tolerance = 0.5): void {
  const diff = Math.abs(((actual - expected + 540) % 360) - 180);
  expect(diff).toBeLessThan(tolerance);
}

describe("lecture de l'axe de visée depuis alpha, beta, gamma", () => {
  test("téléphone à plat, haut vers le nord", () => {
    const reading = readAim(matrixFromEuler(0, 0, 0), "top");
    angleClose(reading.aimAzimuthDeg, 0);
    expect(reading.aimElevationDeg).toBeCloseTo(0, 5);
    angleClose(reading.topHeadingDeg, 0);
  });

  test("téléphone à plat, dos vers le sol : élévation -90, azimut repris du haut", () => {
    const reading = readAim(matrixFromEuler(0, 0, 0), "back");
    expect(reading.aimElevationDeg).toBeCloseTo(-90, 5);
    expect(reading.isAzimuthFromFallback).toBe(true);
    angleClose(reading.aimAzimuthDeg, 0);
  });

  test("téléphone à plat tourné vers l'est (alpha 270)", () => {
    const reading = readAim(matrixFromEuler(270, 0, 0), "top");
    angleClose(reading.aimAzimuthDeg, 90);
  });

  test("téléphone vertical, caméra vers l'est", () => {
    const reading = readAim(matrixFromEuler(270, 90, 0), "back");
    angleClose(reading.aimAzimuthDeg, 90);
    expect(reading.aimElevationDeg).toBeCloseTo(0, 5);
    expect(reading.isAzimuthFromFallback).toBe(false);
  });

  test("téléphone vertical : le haut pointe le ciel, le cap reste celui de la caméra", () => {
    const reading = readAim(matrixFromEuler(270, 90, 0), "top");
    expect(reading.aimElevationDeg).toBeCloseTo(90, 5);
    expect(reading.isAzimuthFromFallback).toBe(true);
    angleClose(reading.aimAzimuthDeg, 90);
    angleClose(reading.topHeadingDeg, 90);
  });

  test("téléphone incliné à 45 degrés vers le sol, caméra vers le sud", () => {
    const reading = readAim(matrixFromEuler(180, 45, 0), "back");
    angleClose(reading.aimAzimuthDeg, 180);
    expect(reading.aimElevationDeg).toBeCloseTo(-45, 5);
  });

  test("haut du téléphone levé de 30 degrés vers l'ouest", () => {
    const reading = readAim(matrixFromEuler(90, 30, 0), "top");
    angleClose(reading.aimAzimuthDeg, 270);
    expect(reading.aimElevationDeg).toBeCloseTo(30, 5);
  });

  test("le roulis n'emporte pas l'azimut du haut du téléphone", () => {
    const reading = readAim(matrixFromEuler(315, 0, 40), "top");
    angleClose(reading.aimAzimuthDeg, 45);
    expect(Math.abs(reading.rollDeg)).toBeCloseTo(40, 5);
  });

  test("téléphone vertical avec roulis : la caméra garde son cap", () => {
    const reading = readAim(matrixFromEuler(0, 80, 25), "back");
    expect(reading.isAzimuthFromFallback).toBe(false);
    expect(reading.aimElevationDeg).toBeGreaterThan(-15);
    expect(reading.aimElevationDeg).toBeLessThan(15);
  });
});

describe("quaternion et matrice d'Euler donnent la même rotation", () => {
  const cases: [number, number, number][] = [
    [0, 0, 0],
    [270, 90, 0],
    [123, -35, 20],
    [45, 60, -70],
    [300, 170, 10],
  ];
  for (const [alpha, beta, gamma] of cases) {
    test(`alpha ${alpha}, beta ${beta}, gamma ${gamma}`, () => {
      const fromEuler = matrixFromEuler(alpha, beta, gamma);
      const fromQuaternion = matrixFromQuaternion(quaternionFromEuler(alpha, beta, gamma));
      for (let row = 0; row < 3; row += 1) {
        for (let col = 0; col < 3; col += 1) {
          expect(fromQuaternion[row]![col]!).toBeCloseTo(fromEuler[row]![col]!, 9);
        }
      }
    });
  }
});

describe("cap boussole iOS et déclinaison", () => {
  test("webkitCompassHeading 90 donne un azimut de 90", () => {
    const reading = readAim(matrixFromEuler(alphaFromCompassHeading(90), 0, 0), "top");
    angleClose(reading.aimAzimuthDeg, 90);
  });

  test("déclinaison est positive vers l'est et reste dans 0..360", () => {
    expect(applyDeclination(359, 2.5)).toBeCloseTo(1.5, 5);
    expect(applyDeclination(10, -12)).toBeCloseTo(358, 5);
  });
});

describe("lissage circulaire", () => {
  test("la moyenne de 350 et 10 est 0, pas 180", () => {
    const smoother = new AngleSmoother(0.5);
    smoother.push(350);
    angleClose(smoother.push(10), 0, 1);
  });

  test("un signal stable a une dispersion quasi nulle", () => {
    const smoother = new AngleSmoother(0.3);
    for (let index = 0; index < 20; index += 1) smoother.push(120);
    expect(smoother.spreadDeg()).toBeLessThan(0.5);
  });
});
