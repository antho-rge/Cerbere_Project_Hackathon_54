import { expect, test } from "bun:test";
import { decodeClientMessage } from "../../src/shared/codec.ts";

test("hello.token est accepté s'il est une chaîne, refusé sinon", () => {
  expect(decodeClientMessage(JSON.stringify({ type: "hello", nodeId: "a", name: "A", kind: "ui", token: "x" })).ok).toBe(true);
  expect(decodeClientMessage(JSON.stringify({ type: "hello", nodeId: "a", name: "A", kind: "ui", token: 42 }))).toEqual({ ok: false, reason: "hello.token" });
});

test("orderStatus est validé", () => {
  expect(decodeClientMessage(JSON.stringify({ type: "orderStatus", orderId: "o-1", nodeId: "a", status: "done", result: { bytes: 1 } })).ok).toBe(true);
  expect(decodeClientMessage(JSON.stringify({ type: "orderStatus", orderId: "o-1", nodeId: "a", status: "fini" })).ok).toBe(false);
});
