import { spawn, spawnSync } from "node:child_process";
import { resolve } from "node:path";

const PORT = Number(process.env.PORT ?? 8780);
const APP_ROOT = resolve(import.meta.dir, "..");
const SCENARIO = process.argv[2] ?? "traversee";

function adb(...args: string[]) {
  return spawnSync("adb", args, { encoding: "utf8" });
}

if (spawnSync("which", ["adb"]).status !== 0) {
  console.error("adb n'est pas installé : brew install android-platform-tools");
  process.exit(1);
}

const devices = adb("devices").stdout.split("\n").slice(1).filter((line) => line.trim().endsWith("device"));
if (devices.length === 0) {
  console.error("Aucun téléphone Android vu par adb.");
  console.error("  1. Options pour les développeurs > Débogage USB : activé");
  console.error("  2. Brancher le câble, accepter l'empreinte sur le téléphone");
  console.error("  3. Vérifier avec : adb devices");
  console.error("iPhone : pas d'adb, utiliser bun run tunnel ou bun run lan.");
  process.exit(1);
}

const reverse = adb("reverse", `tcp:${PORT}`, `tcp:${PORT}`);
if (reverse.status !== 0) {
  console.error(`adb reverse a échoué : ${reverse.stderr}`);
  process.exit(1);
}
console.log(`Téléphone relié : sur le téléphone, ouvrir Chrome à http://localhost:${PORT}`);
console.log("localhost est un contexte sécurisé : GPS et boussole fonctionnent sans HTTPS.\n");

const server = spawn("bun", ["run", "src/server/main.ts", "--scenario", SCENARIO, "--port", String(PORT)], { cwd: APP_ROOT, stdio: "inherit" });

let isStopping = false;
function stop(code: number): void {
  if (isStopping) return;
  isStopping = true;
  server.kill("SIGTERM");
  adb("reverse", "--remove", `tcp:${PORT}`);
  console.log("\nRedirection adb retirée, serveur arrêté.");
  process.exit(code);
}
process.on("SIGINT", () => stop(0));
process.on("SIGTERM", () => stop(0));
server.on("exit", (code) => stop(code ?? 0));
