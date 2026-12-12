import { expect, test } from "bun:test";
import { Hub, type Client } from "../../src/server/hub.ts";
import type { ServerMessage, SpectrumRelayMessage } from "../../src/shared/protocol.ts";

function makeHub() {
  return new Hub({ sessionsDir: "/nonexistent" });
}

function connect(hub: Hub) {
  const received: ServerMessage[] = [];
  const client: Client = hub.open({ send: (data) => received.push(JSON.parse(data) as ServerMessage), close: () => undefined });
  return { client, received, spectra: () => received.filter((message): message is SpectrumRelayMessage => message.type === "spectrumRelay") };
}

function spectrum(nodeId: string, band: string, t: number) {
  return { type: "spectrum" as const, nodeId, t, centerHz: band === "5g8" ? 5.8e9 : 2.44e9, spanHz: 4e7, binsDb: [-90, -60, -90], band, marks: [{ freqHz: 5.8e9, bwHz: 1.8e7, label: "dji" }] };
}

test("le spectre ne part qu'aux écrans abonnés, avec bande et marques, 10 par seconde au plus par poste et par bande", async () => {
  const hub = makeHub();
  const station = connect(hub);
  const screen = connect(hub);
  const other = connect(hub);
  hub.receive(station.client, { type: "hello", nodeId: "n-sdr", name: "SDR", kind: "sdr" });
  hub.receive(screen.client, { type: "hello", nodeId: "ui-1", name: "Écran", kind: "ui" });
  hub.receive(other.client, { type: "hello", nodeId: "ui-2", name: "Autre", kind: "ui" });
  hub.receive(screen.client, { type: "control", command: { action: "watchSpectrum", nodeIds: ["n-sdr"] } });
  hub.receive(other.client, { type: "control", command: { action: "watchSpectrum", nodeIds: [] } });
  for (let index = 0; index < 5; index += 1) {
    hub.receive(station.client, spectrum("n-sdr", "5g8", index));
    hub.receive(station.client, spectrum("n-sdr", "2g4", index));
  }
  expect(screen.spectra()).toHaveLength(2);
  expect(screen.spectra()[0]).toMatchObject({ band: "5g8", marks: [{ freqHz: 5.8e9, bwHz: 1.8e7, label: "dji" }] });
  expect(other.spectra()).toHaveLength(0);
  await Bun.sleep(120);
  hub.receive(station.client, spectrum("n-sdr", "5g8", 10));
  expect(screen.spectra()).toHaveLength(3);
  hub.stop();
});

test("un écran qui s'abonne reçoit tout de suite la dernière image de chaque bande ; sans abonnement, rien", () => {
  const hub = makeHub();
  const station = connect(hub);
  const late = connect(hub);
  hub.receive(station.client, { type: "hello", nodeId: "n-sdr", name: "SDR", kind: "sdr" });
  hub.receive(late.client, { type: "hello", nodeId: "ui-1", name: "Écran", kind: "ui" });
  hub.receive(station.client, spectrum("n-sdr", "5g8", 1));
  hub.receive(station.client, spectrum("n-sdr", "2g4", 1));
  expect(late.spectra()).toHaveLength(0);
  hub.receive(late.client, { type: "control", command: { action: "watchSpectrum", nodeIds: null } });
  expect(late.spectra().map((message) => message.band).sort()).toEqual(["2g4", "5g8"]);
  hub.stop();
});
