import { expect, test } from "bun:test";
import { AnnouncementBoard, SUSPECT_AFTER_MS, type MeasuredTrack } from "../../src/server/announcements.ts";
import { EventLog } from "../../src/server/events.ts";
import { NodeRegistry } from "../../src/server/registry.ts";
import type { RemoteIdMessage } from "../../src/shared/protocol.ts";
import { macTrack } from "./droneFixtures.ts";
import { offset } from "./harness.ts";

const MAC = "60:60:1f:00:00:02";

function board() {
  let clock = 1_765_500_000_000;
  const registry = new NodeRegistry();
  const record = registry.upsertFromHello({ type: "hello", nodeId: "tel-1", name: "Tel", kind: "phone", caps: { calDbm: 0 } }, { linkId: "l", origin: "socket", send: () => {} }, clock);
  const announcements = new AnnouncementBoard(new EventLog(() => clock), () => clock);
  const announce = (east: number, north: number) => {
    const at = offset(east, north);
    const message: RemoteIdMessage = { type: "remoteid", nodeId: "tel-1", t: clock, transport: "ble4", rssiDb: -70, mac: MAC, uasId: "1581FTEST", drone: { lat: at.lat, lon: at.lon } };
    announcements.onRemoteId(message, record, clock);
  };
  const run = (seconds: number, east: number, north: number, track: MeasuredTrack | null) => {
    for (let second = 0; second < seconds; second += 1) {
      clock += 1_000;
      announce(east, north);
      announcements.step(track ? [track] : []);
    }
    return announcements.state()[0]!;
  };
  return { run };
}

function measured(cep90M: number): MeasuredTrack {
  return { state: { ...macTrack("m-1", MAC, "1581FTEST", 0, 0), estimate: { ...offset(0, 0), cep50M: cep90M / 2, cep90M } }, credibleLevelAt: () => null };
}

test("annonce à 400 m d'une piste floue : non vérifiable, ni cohérent ni suspect", () => {
  const drone = board().run(10, 400, 0, measured(600));
  expect(drone.isSuspect).toBe(false);
  expect(drone.verdict).toBe("non vérifiable");
});

test("annonce sans piste mesurée : non vérifiable", () => {
  expect(board().run(3, 0, 0, null).verdict).toBe("non vérifiable");
});

test("annonce proche d'une piste précise : cohérent", () => {
  expect(board().run(10, 40, 0, measured(120)).verdict).toBe("cohérent");
});

test("annonce à 400 m d'une piste précise : suspect", () => {
  const drone = board().run(Math.ceil(SUSPECT_AFTER_MS / 1000) + 2, 400, 0, measured(120));
  expect(drone.isSuspect).toBe(true);
  expect(drone.verdict).toBe("suspect");
});
