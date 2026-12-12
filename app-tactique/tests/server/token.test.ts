import { afterAll, expect, test } from "bun:test";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { startServer, type RunningServer } from "../../src/server/server.ts";
import type { ServerMessage } from "../../src/shared/protocol.ts";

const TOKEN = "s3cret-equipe";
const started: RunningServer[] = [];

afterAll(async () => {
  for (const running of started) await running.stop();
});

async function serve(token: string | null): Promise<string> {
  const running = await startServer({ port: 0, hostname: "127.0.0.1", token, sessionsDir: mkdtempSync(join(tmpdir(), "jeton-")), cataloguePath: join(tmpdir(), "absent.json") });
  started.push(running);
  return `127.0.0.1:${running.server.port}`;
}

type Exchange = { messages: ServerMessage[]; isClosed: boolean };

async function helloWith(address: string, token: string | undefined): Promise<Exchange> {
  const socket = new WebSocket(`ws://${address}/ws`);
  const exchange: Exchange = { messages: [], isClosed: false };
  socket.onmessage = (event) => exchange.messages.push(JSON.parse(String(event.data)) as ServerMessage);
  socket.onclose = () => {
    exchange.isClosed = true;
  };
  await new Promise((resolve) => (socket.onopen = resolve));
  socket.send(JSON.stringify({ type: "hello", nodeId: "ui-1", name: "Carte", kind: "ui", ...(token === undefined ? {} : { token }) }));
  await Bun.sleep(150);
  if (!exchange.isClosed) socket.close();
  return exchange;
}

test("avec JETON : hello sans jeton ou avec un mauvais jeton refusé et connexion fermée", async () => {
  const address = await serve(TOKEN);
  for (const token of [undefined, "faux"]) {
    const refused = await helloWith(address, token);
    expect(refused.isClosed).toBe(true);
    expect(refused.messages[0]).toEqual({ type: "error", reason: "jeton refusé : connexion fermée" });
  }
  const accepted = await helloWith(address, TOKEN);
  expect(accepted.isClosed).toBe(false);
  expect(accepted.messages[0]!.type).toBe("welcome");
});

test("avec JETON : les routes /api demandent le jeton (en-tête ou paramètre)", async () => {
  const address = await serve(TOKEN);
  expect((await fetch(`http://${address}/api/drones`)).status).toBe(401);
  expect((await fetch(`http://${address}/api/catalogue?jeton=faux`)).status).toBe(401);
  expect((await fetch(`http://${address}/api/inconnue`)).status).toBe(401);
  expect((await fetch(`http://${address}/api/drones`, { headers: { "x-jeton": TOKEN } })).status).toBe(200);
  const catalogue = (await (await fetch(`http://${address}/api/catalogue?jeton=${TOKEN}`)).json()) as { source: string };
  expect(catalogue.source).toBe("secours");
  expect((await fetch(`http://${address}/api/state`, { headers: { authorization: `Bearer ${TOKEN}` } })).status).toBe(200);
});

test("sans JETON : rien ne change", async () => {
  const address = await serve(null);
  expect((await fetch(`http://${address}/api/drones`)).status).toBe(200);
  expect((await helloWith(address, undefined)).messages[0]!.type).toBe("welcome");
});
