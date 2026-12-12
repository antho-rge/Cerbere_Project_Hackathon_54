import { destination, distanceM } from "../../src/shared/geo.ts";
import type { ClientMessage, ServerMessage, TaskMessage } from "../../src/shared/protocol.ts";
import { Engine } from "../../src/server/engine.ts";
import type { Link } from "../../src/server/link.ts";

export const START = 1_765_500_000_000;
export const CENTER = { lat: 48.7152, lon: 6.2046 };
export const RSSI_AT_1M_DBM = -38;
export const FUSION_EXPONENT = 2.5;

export type FakeNode = { nodeId: string; link: Link; received: ServerMessage[]; send(message: ClientMessage): boolean; tasks(): TaskMessage[] };

export type Harness = {
  engine: Engine;
  now(): number;
  advance(ms: number): void;
  join(nodeId: string, hello: Omit<Extract<ClientMessage, { type: "hello" }>, "type" | "nodeId">, at?: { lat: number; lon: number }): FakeNode;
};

export function makeHarness(seed = 1): Harness {
  let clock = START;
  const engine = new Engine(() => clock, seed);
  return {
    engine,
    now: () => clock,
    advance(ms: number) {
      for (let elapsed = 0; elapsed < ms; elapsed += 40) {
        clock += 40;
        engine.step();
      }
    },
    join(nodeId, hello, at) {
      const received: ServerMessage[] = [];
      const link: Link = { linkId: `link-${nodeId}`, origin: "socket", send: (message) => received.push(message) };
      const node: FakeNode = {
        nodeId,
        link,
        received,
        send: (message) => engine.receive(link, message),
        tasks: () => received.filter((message): message is TaskMessage => message.type === "task"),
      };
      node.send({ type: "hello", nodeId, ...hello });
      if (at) node.send({ type: "pose", nodeId, t: clock, lat: at.lat, lon: at.lon, accM: 4 });
      return node;
    },
  };
}

export function offset(eastM: number, northM: number): { lat: number; lon: number } {
  const east = destination(CENTER.lat, CENTER.lon, 90, eastM);
  return destination(east.lat, east.lon, 0, northM);
}

export function modelRssi(node: { lat: number; lon: number }, target: { lat: number; lon: number }, altM = 40): number {
  const distance = Math.hypot(distanceM(node.lat, node.lon, target.lat, target.lon), altM - 1.5);
  return Math.round(RSSI_AT_1M_DBM - 10 * FUSION_EXPONENT * Math.log10(distance));
}

export const WIFI_CAPS = { sdr: "none", radios: ["wifi", "ble"] as ("wifi" | "ble")[], fMinHz: 2.4e9, fMaxHz: 5.9e9, maxRateHz: 0, iq: false, calDbm: 0, remoteId: true };
