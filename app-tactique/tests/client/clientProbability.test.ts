import { describe, expect, test } from "bun:test";
import { confidenceOf, massThresholds, shade } from "../../src/client/map/probability.ts";
import { contourSegments, regionContours } from "../../src/client/map/probabilityContours.ts";

describe("régions de probabilité", () => {
  test("place les seuils qui contiennent 50 et 90 % de la masse", () => {
    const values = [200, 100, 50, 30, 10, 0, 0, 0];
    const thresholds = massThresholds(values)!;
    expect(thresholds.peak).toBe(200);
    expect(thresholds.inner).toBe(200);
    expect(thresholds.outer).toBe(30);
  });

  test("ne propose rien pour une surface vide", () => {
    expect(massThresholds([0, 0, 0])).toBeNull();
  });

  test("baisse la confiance quand la région probable s'étale", () => {
    const thresholds = { inner: 10, outer: 5, peak: 20 };
    expect(confidenceOf(thresholds, 100, 5)).toBeGreaterThan(confidenceOf(thresholds, 100, 40));
    expect(confidenceOf(null, 100, 5)).toBe(0);
  });

  test("dégradé monotone d'une teinte à l'autre", () => {
    expect(shade(0, [0, 0, 0], [200, 100, 50])).toEqual([0, 0, 0]);
    expect(shade(1, [0, 0, 0], [200, 100, 50])).toEqual([200, 100, 50]);
    expect(shade(0.5, [0, 0, 0], [200, 100, 50])[0]).toBe(100);
  });
});

describe("contours des régions", () => {
  test("entoure une bosse d'une ligne fermée", () => {
    const values = [0, 0, 0, 0, 10, 0, 0, 0, 0];
    const segments = contourSegments(values, 3, 3, 5);
    expect(segments).toHaveLength(4);
    const points = segments.flatMap(([x1, y1, x2, y2]) => [`${x1},${y1}`, `${x2},${y2}`]);
    const counts = new Map<string, number>();
    for (const point of points) counts.set(point, (counts.get(point) ?? 0) + 1);
    expect([...counts.values()].every((count) => count === 2)).toBe(true);
    expect(segments.every((segment) => segment.every((value) => value >= 0.5 && value <= 1.5))).toBe(true);
  });

  test("ne trace rien sous le seuil", () => {
    expect(contourSegments([1, 1, 1, 1], 2, 2, 5)).toEqual([]);
  });
  test("reprend les contours fermés du serveur quand il les donne", () => {
    const ring: [number, number][] = [[6, 45], [6.001, 45], [6.001, 45.001]];
    const features = regionContours({ p50: [ring], p90: [] });
    expect(features).toHaveLength(1);
    expect(features[0]!.properties?.role).toBe("region-50");
    expect((features[0]!.geometry as { coordinates: number[][][] }).coordinates[0]).toHaveLength(4);
    expect(regionContours(undefined)).toEqual([]);
  });
});
