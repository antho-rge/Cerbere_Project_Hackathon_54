import { expect, test } from "bun:test";
import { describeOffAxis, isInField, measureFromCamera } from "../../src/shared/cameraGeometry.ts";
import { checkCameraInput } from "../../src/shared/cameraInput.ts";
import { decodeClientMessage } from "../../src/shared/codec.ts";
import { destination } from "../../src/shared/geo.ts";

const BASE = { name: "iPhone 15", lat: 48.811264, lon: 7.837675 };

test("une caméra valide garde ses champs, l'azimut est ramené dans [0 ; 360[", () => {
  const checked = checkCameraInput({ ...BASE, name: "  iPhone 15 ", headingDeg: -10, hfovDeg: 37, rangeM: 200, heightM: 1.2, note: " lampadaire " });
  expect(checked).toEqual({ ok: true, input: { ...BASE, headingDeg: 350, hfovDeg: 37, rangeM: 200, heightM: 1.2, note: "lampadaire" } });
  expect(checkCameraInput({ ...BASE, headingDeg: 720 })).toMatchObject({ ok: true, input: { headingDeg: 0 } });
});

test("les champs facultatifs absents restent absents pour garder la valeur à la modification", () => {
  const checked = checkCameraInput(BASE);
  expect(checked).toEqual({ ok: true, input: BASE });
  expect(checkCameraInput({ ...BASE, headingDeg: null, note: "" })).toEqual({ ok: true, input: { ...BASE, headingDeg: null, note: null } });
});

test("refus : bornes, nom, identifiant, note", () => {
  const reasons = [
    { ...BASE, name: " " },
    { ...BASE, name: "x".repeat(41) },
    { ...BASE, lat: 91 },
    { ...BASE, lon: -181 },
    { ...BASE, hfovDeg: 0.5 },
    { ...BASE, hfovDeg: 180 },
    { ...BASE, rangeM: 4 },
    { ...BASE, rangeM: 5001 },
    { ...BASE, headingDeg: "nord" },
    { ...BASE, cameraId: "iPhone 15" },
    { ...BASE, cameraId: "a".repeat(41) },
    { ...BASE, note: "n".repeat(161) },
    null,
  ].map((value) => checkCameraInput(value));
  expect(reasons.every((result) => !result.ok)).toBe(true);
  expect(checkCameraInput({ ...BASE, hfovDeg: 1, rangeM: 5000, cameraId: "a".repeat(40) }).ok).toBe(true);
});

test("le décodeur valide setCamera et removeCamera", () => {
  const good = decodeClientMessage(JSON.stringify({ type: "control", command: { action: "setCamera", camera: { ...BASE, headingDeg: 370 } } }));
  expect(good).toEqual({ ok: true, message: { type: "control", command: { action: "setCamera", camera: { ...BASE, headingDeg: 10 } } } });
  const bad = decodeClientMessage(JSON.stringify({ type: "control", command: { action: "setCamera", camera: { ...BASE, rangeM: 2 } } }));
  expect(bad.ok).toBe(false);
  expect(bad.ok ? "" : bad.reason).toContain("portée");
  expect(decodeClientMessage(JSON.stringify({ type: "control", command: { action: "removeCamera", cameraId: "iphone-15" } })).ok).toBe(true);
  expect(decodeClientMessage(JSON.stringify({ type: "control", command: { action: "removeCamera", cameraId: "" } })).ok).toBe(false);
  expect(decodeClientMessage(JSON.stringify({ type: "control", command: { action: "resetTracks" } })).ok).toBe(true);
});

test("dans le champ : distance, demi-angle, gauche négative, droite positive", () => {
  const camera = { ...BASE, headingDeg: 90, hfovDeg: 60, rangeM: 150 };
  const ahead = destination(BASE.lat, BASE.lon, 90, 100);
  const left = destination(BASE.lat, BASE.lon, 70, 100);
  const right = destination(BASE.lat, BASE.lon, 115, 100);
  const outsideAngle = destination(BASE.lat, BASE.lon, 125, 100);
  const tooFar = destination(BASE.lat, BASE.lon, 90, 160);
  const measureOf = (point: { lat: number; lon: number }) => measureFromCamera(camera, point.lat, point.lon);
  expect(measureOf(ahead)!.distanceM).toBeCloseTo(100, 1);
  expect(measureOf(left)!.offAxisDeg).toBeCloseTo(-20, 1);
  expect(measureOf(right)!.offAxisDeg).toBeCloseTo(25, 1);
  expect([ahead, left, right, outsideAngle, tooFar].map((point) => isInField(camera, measureOf(point)))).toEqual([true, true, true, false, false]);
});

test("passage par le nord : axe à 350°, piste à 5°", () => {
  const camera = { ...BASE, headingDeg: 350, hfovDeg: 37, rangeM: 200 };
  const point = destination(BASE.lat, BASE.lon, 5, 80);
  const measure = measureFromCamera(camera, point.lat, point.lon)!;
  expect(measure.offAxisDeg).toBeCloseTo(15, 1);
  expect(isInField(camera, measure)).toBe(true);
  const beyond = destination(BASE.lat, BASE.lon, 10, 80);
  expect(isInField(camera, measureFromCamera(camera, beyond.lat, beyond.lon))).toBe(false);
  const westOfNorth = destination(BASE.lat, BASE.lon, 335, 80);
  expect(measureFromCamera({ ...camera, headingDeg: 5 }, westOfNorth.lat, westOfNorth.lon)!.offAxisDeg).toBeCloseTo(-30, 1);
});

test("sans orientation, aucune mesure et jamais dans le champ", () => {
  const camera = { ...BASE, headingDeg: null, hfovDeg: 65, rangeM: 150 };
  expect(measureFromCamera(camera, BASE.lat + 0.0001, BASE.lon)).toBeNull();
  expect(isInField(camera, null)).toBe(false);
});

test("libellé de l'écart à l'axe", () => {
  expect(describeOffAxis(-12.2)).toBe("12° à gauche de l'axe");
  expect(describeOffAxis(7.6)).toBe("8° à droite de l'axe");
  expect(describeOffAxis(0.3)).toBe("dans l'axe");
});
