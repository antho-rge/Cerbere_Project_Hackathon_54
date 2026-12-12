import { expect, test } from "bun:test";
import { ORDER_HISTORY } from "../../src/server/orders/orderBook.ts";
import type { OrderMessage, OrderState, ServerMessage } from "../../src/shared/protocol.ts";
import { WIFI_CAPS, makeHarness, offset } from "./harness.ts";

const SDR_CAPS = { sdr: "hackrf", fMinHz: 1e6, fMaxHz: 6e9, maxRateHz: 20e6, iq: true, orders: ["captureIq" as const, "watchBand" as const] };

function ordersOf(received: ServerMessage[]): OrderMessage[] {
  return received.filter((message): message is OrderMessage => message.type === "order");
}

function orderState(harness: ReturnType<typeof makeHarness>, orderId: string): OrderState {
  return harness.engine.state().orders!.find((order) => order.orderId === orderId)!;
}

test("cycle complet d'un ordre : envoi, refus motivé, états successifs, fin", () => {
  const harness = makeHarness();
  const sdr = harness.join("sdr-1", { name: "SDR", kind: "sdr", caps: SDR_CAPS }, offset(0, 0));
  harness.join("pc-1", { name: "PC", kind: "sdr", caps: WIFI_CAPS }, offset(50, 0));
  const issued = harness.engine.issueOrder(
    { nodeIds: ["sdr-1", "pc-1", "absent"], order: "captureIq", params: { centerHz: 5_785_000_000, rateHz: 20_000_000, durationMs: 500 } },
    "ui-1",
  );
  expect(issued.ok).toBe(true);
  const orderId = issued.ok ? issued.orderId : "";
  const sent = ordersOf(sdr.received);
  expect(sent.length).toBe(1);
  expect(sent[0]!.params).toEqual({ centerHz: 5_785_000_000, rateHz: 20_000_000, durationMs: 500 });
  expect(sent[0]!.issuedBy).toBe("ui-1");
  const perNode = orderState(harness, orderId).perNode;
  expect(perNode.map((progress) => progress.status)).toEqual(["sent", "refused", "refused"]);
  expect(perNode[1]!.reason).toContain("ne sait pas");
  expect(perNode[2]!.reason).toBe("agent inconnu");

  sdr.send({ type: "orderStatus", orderId, nodeId: "sdr-1", status: "running", progress: 0.4 });
  expect(orderState(harness, orderId).perNode[0]!.progress).toBe(0.4);
  sdr.send({ type: "orderStatus", orderId, nodeId: "sdr-1", status: "done", progress: 1, result: { bytes: 20_000_000, file: "capture.cs8", nested: { x: 1 } as never } });
  const done = orderState(harness, orderId).perNode[0]!;
  expect(done.status).toBe("done");
  expect(done.result).toEqual({ bytes: 20_000_000, file: "capture.cs8" });
  sdr.send({ type: "orderStatus", orderId, nodeId: "sdr-1", status: "running", progress: 0.1 });
  expect(orderState(harness, orderId).perNode[0]!.status).toBe("done");
  expect(harness.engine.events.recent().some((event) => event.text.includes(`Ordre ${orderId} terminé`))).toBe(true);
});

test("paramètres invalides ou ordre inconnu : refusé avec une raison", () => {
  const harness = makeHarness();
  harness.join("sdr-1", { name: "SDR", kind: "sdr", caps: SDR_CAPS }, offset(0, 0));
  const noRate = harness.engine.issueOrder({ nodeIds: ["sdr-1"], order: "captureIq", params: { centerHz: 5.7e9 } }, null);
  expect(noRate).toEqual({ ok: false, reason: "captureIq : rateHz attendu (60 MHz au plus)" });
  expect(harness.engine.issueOrder({ nodeIds: ["sdr-1"], order: "jam", params: {} }, null).ok).toBe(false);
  expect(harness.engine.issueOrder({ nodeIds: [], order: "watchBand", params: { lowHz: 2.4e9, highHz: 2.5e9 } }, null).ok).toBe(false);
  expect(harness.engine.issueOrder({ nodeIds: ["sdr-1"], order: "identify", params: { trackId: "k-404" } }, null).ok).toBe(false);
});

test("annulation et expiration", () => {
  const harness = makeHarness();
  const sdr = harness.join("sdr-1", { name: "SDR", kind: "sdr", caps: SDR_CAPS }, offset(0, 0));
  const first = harness.engine.issueOrder({ nodeIds: ["sdr-1"], order: "watchBand", params: { lowHz: 2.4e9, highHz: 2.4835e9, durationMs: 1_000 } }, null);
  const second = harness.engine.issueOrder({ nodeIds: ["sdr-1"], order: "watchBand", params: { lowHz: 5.725e9, highHz: 5.85e9, durationMs: 1_000 } }, null);
  const firstId = first.ok ? first.orderId : "";
  const secondId = second.ok ? second.orderId : "";
  expect(harness.engine.control({ action: "cancelOrder", orderId: firstId })).toBe(true);
  expect(sdr.received.some((message) => message.type === "orderCancel" && message.orderId === firstId)).toBe(true);
  const cancelled = orderState(harness, firstId);
  expect(cancelled.isCancelled).toBe(true);
  expect(cancelled.perNode[0]!).toMatchObject({ status: "failed", reason: "annulé par l'opérateur" });
  harness.advance(22_000);
  expect(orderState(harness, secondId).perNode[0]!.reason).toContain("expiré");
  expect(harness.engine.control({ action: "cancelOrder", orderId: "o-404" })).toBe(false);
});

test("l'historique garde les 50 derniers ordres", () => {
  const harness = makeHarness();
  harness.join("sdr-1", { name: "SDR", kind: "sdr", caps: SDR_CAPS }, offset(0, 0));
  for (let index = 0; index < ORDER_HISTORY + 5; index += 1) {
    harness.engine.issueOrder({ nodeIds: ["sdr-1"], order: "watchBand", params: { lowHz: 2.4e9, highHz: 2.48e9 } }, null);
  }
  const orders = harness.engine.state().orders!;
  expect(orders.length).toBe(ORDER_HISTORY);
  expect(orders.at(-1)!.orderId).toBe(`o-${ORDER_HISTORY + 5}`);
});

test("agents simulés : les ordres s'exécutent et rendent un résultat plausible", () => {
  const harness = makeHarness(12);
  harness.engine.control({ action: "loadScenario", scenarioId: "mixte-24-58" });
  harness.advance(30_000);
  const nodes = harness.engine.registry.all();
  const sdrEast = nodes.find((record) => record.name === "SDR Est")!.nodeId;
  const pcWifi = nodes.find((record) => record.name === "PC Wi-Fi")!.nodeId;
  const parrotMac = harness.engine.world.truth().find((emitter) => emitter.emission === "wifi-parrot")!.mac!;
  const djiTrack = harness.engine.allTracks().find((track) => track.trackId.startsWith("k-") && track.signature === "dji")!;
  const issue = (nodeIds: string[], order: string, params: Record<string, unknown>) => {
    const result = harness.engine.issueOrder({ nodeIds, order, params }, "ui");
    if (!result.ok) throw new Error(result.reason);
    return result.orderId;
  };
  const watch = issue([sdrEast], "watchBand", { lowHz: 5.725e9, highHz: 5.85e9, durationMs: 3_000 });
  const follow = issue([pcWifi], "followMac", { mac: parrotMac, durationMs: 3_000 });
  const sweep = issue([sdrEast], "bearingSweep", { trackId: djiTrack.trackId, durationMs: 3_000 });
  const identify = issue([sdrEast], "identify", { trackId: djiTrack.trackId, durationMs: 2_000 });
  const capture = issue([sdrEast, pcWifi], "captureIq", { centerHz: 5.785e9, rateHz: 20e6, durationMs: 500 });
  harness.advance(1_000);
  expect(["accepted", "running"]).toContain(orderState(harness, watch).perNode[0]!.status);
  harness.advance(6_000);
  const resultOf = (orderId: string) => orderState(harness, orderId).perNode[0]!;
  expect(resultOf(watch)).toMatchObject({ status: "done", progress: 1 });
  expect(typeof resultOf(watch).result!.meanDb).toBe("number");
  expect(resultOf(follow).result!.frames).toBeGreaterThan(0);
  expect(resultOf(sweep).result!.azimuthDeg).not.toBeNull();
  expect(String(resultOf(identify).result!.protocolId)).toContain("dji");
  expect(resultOf(capture).result!.bytes).toBe(20_000_000);
  expect(orderState(harness, capture).perNode[1]!.status).toBe("refused");
}, 30_000);
