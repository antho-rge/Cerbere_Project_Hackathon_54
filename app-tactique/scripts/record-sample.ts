import { existsSync, rmSync, statSync } from "node:fs";
import { join, resolve } from "node:path";
import { Engine } from "../src/server/engine.ts";
import { Recorder, attachRecorder } from "../src/server/recording.ts";

const SCENARIO_ID = process.argv[2] ?? "traversee";
const DURATION_S = Number(process.argv[3] ?? 90);
const STEP_MS = 40;
const OUTPUT = join(resolve(import.meta.dir, ".."), "sessions", "exemple.jsonl");

let clock = Date.UTC(2026, 11, 12, 9, 0, 0);
const engine = new Engine(() => clock, 12);
if (!engine.control({ action: "loadScenario", scenarioId: SCENARIO_ID })) throw new Error(`scénario inconnu : ${SCENARIO_ID}`);
if (existsSync(OUTPUT)) rmSync(OUTPUT);
const recorder = new Recorder(OUTPUT, { startedAt: clock, scenarioId: SCENARIO_ID, center: engine.world.center });
attachRecorder(engine, recorder);
for (let elapsed = 0; elapsed < DURATION_S * 1000; elapsed += STEP_MS) {
  clock += STEP_MS;
  engine.step();
  if (elapsed % 1000 === 0) recorder.truth(engine.world.truth(), clock);
}
recorder.flush();
const state = engine.state();
const confirmed = state.tracks.filter((track) => track.status === "confirmed");
console.log(`Session écrite : ${OUTPUT}`);
console.log(`  ${DURATION_S} s de « ${SCENARIO_ID} », ${recorder.messageCount} messages, ${Math.round(statSync(OUTPUT).size / 1024)} Ko`);
console.log(`  pistes confirmées à la fin : ${confirmed.map((track) => `${track.trackId} (erreur ${track.errorM} m, CEP50 ${track.estimate?.cep50M} m)`).join(", ") || "aucune"}`);
console.log(`Rejouer : bun run replay`);
