import { expect, test } from "bun:test";
import type { AmplitudeMessage, Signature } from "../../src/shared/protocol.ts";
import { WIFI_CAPS, makeHarness, offset } from "./harness.ts";

const WIDE_CAPS = { sdr: "hackrf", radios: ["sdr"] as "sdr"[], fMinHz: 1e6, fMaxHz: 6e9, maxRateHz: 20e6, iq: true };
const VIDEO_HZ = 2_414_500_000;

function burst(nodeId: string, t0: number, followedSignature: Signature): AmplitudeMessage {
  const samplesDb = Array.from({ length: 20 }, () => -40);
  return { type: "amplitude", nodeId, t0, dtMs: 50, freqHz: VIDEO_HZ, bwHz: 20e6, samplesDb, noiseFloorDb: -75, followedSignature };
}

function runWithFollowed(followedSignature: Signature): string[] {
  const harness = makeHarness();
  const first = harness.join("sdr-1", { name: "Un", kind: "sdr", caps: WIDE_CAPS }, offset(-200, 0));
  const second = harness.join("sdr-2", { name: "Deux", kind: "sdr", caps: WIDE_CAPS }, offset(200, 0));
  first.send({ type: "detection", nodeId: "sdr-1", t: harness.now(), freqHz: VIDEO_HZ, bwHz: 20e6, rssiDb: -40, snrDb: 30, signature: "dji", confidence: 0.7 });
  for (let second_ = 0; second_ < 4; second_ += 1) {
    first.send(burst("sdr-1", harness.now(), "dji"));
    second.send(burst("sdr-2", harness.now(), followedSignature));
    harness.advance(1_000);
  }
  const track = harness.engine.state().tracks.find((candidate) => candidate.signature === "dji")!;
  return [...(track.detectedBy ?? [])].sort();
}

test("une amplitude marquée wifi ne compte pas pour une piste dji", () => {
  expect(runWithFollowed("dji")).toContain("sdr-2");
  expect(runWithFollowed("wifi")).not.toContain("sdr-2");
});

test("un Remote ID sans niveau connu ouvre la piste mais ne nourrit pas la localisation", () => {
  const harness = makeHarness();
  const phone = harness.join("tel-a", { name: "Alpha", kind: "phone", caps: WIFI_CAPS }, offset(-200, 0));
  const other = harness.join("tel-b", { name: "Bravo", kind: "phone", caps: WIFI_CAPS }, offset(200, 0));
  for (let second = 0; second < 5; second += 1) {
    phone.send({ type: "remoteid", nodeId: "tel-a", t: harness.now(), transport: "wifi-nan", rssiDb: 0, isRssiKnown: false, uasId: "1581F5FJD239C00DW22E" });
    other.send({ type: "remoteid", nodeId: "tel-b", t: harness.now(), transport: "wifi-nan", rssiDb: 0, isRssiKnown: false, uasId: "1581F5FJD239C00DW22E" });
    harness.advance(1_000);
  }
  const state = harness.engine.state();
  expect(state.announced!.length).toBe(1);
  const track = state.tracks.find((candidate) => candidate.uasId === "1581F5FJD239C00DW22E");
  expect(track?.estimate ?? null).toBeNull();
});
