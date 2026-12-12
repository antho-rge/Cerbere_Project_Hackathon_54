import { describe, expect, test } from "bun:test";
import { SweepRecorder } from "../../src/client/sensors/sweep.ts";

function simulate(trueAzimuth: number, noise: number): SweepRecorder {
  const recorder = new SweepRecorder();
  for (let azimuth = 0; azimuth < 360; azimuth += 2) {
    const offset = Math.abs(((azimuth - trueAzimuth + 540) % 360) - 180);
    const gain = -Math.min(18, 12 * (offset / 60) ** 2);
    recorder.add(azimuth, -60 + gain + noise * Math.sin(azimuth * 7.3));
  }
  return recorder;
}

describe("relèvement par balayage", () => {
  test("retrouve le maximum à quelques degrés près", () => {
    const result = simulate(285, 0.5).result();
    expect(result).not.toBeNull();
    const error = Math.abs(((result!.azimuthDeg - 285 + 540) % 360) - 180);
    expect(error).toBeLessThan(6);
    expect(result!.coverage).toBeGreaterThan(0.95);
  });

  test("passe le nord sans se tromper", () => {
    const result = simulate(358, 0.3).result();
    const error = Math.abs(((result!.azimuthDeg - 358 + 540) % 360) - 180);
    expect(error).toBeLessThan(6);
  });

  test("refuse de conclure avec trop peu de mesures", () => {
    const recorder = new SweepRecorder();
    recorder.add(10, -50);
    recorder.add(20, -52);
    expect(recorder.result()).toBeNull();
  });
});
