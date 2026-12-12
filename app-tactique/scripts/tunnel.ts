import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { resolve } from "node:path";
import { terminalQr } from "../src/server/network.ts";

const PORT = Number(process.env.PORT ?? 8780);
const APP_ROOT = resolve(import.meta.dir, "..");
const SCENARIO = process.argv[2] ?? "traversee";
const TUNNEL_URL_PATTERN = /https:\/\/[a-z0-9-]+\.trycloudflare\.com/;

function hasCommand(name: string): boolean {
  return spawnSync("which", [name]).status === 0;
}

if (!hasCommand("cloudflared")) {
  console.error("cloudflared n'est pas installé.");
  console.error("  macOS : brew install cloudflared");
  console.error("Autres chemins HTTPS : bun run usb (Android branché) ou bun run lan (même Wi-Fi).");
  process.exit(1);
}

const children: ChildProcess[] = [];
let isStopping = false;

function stopAll(code: number): void {
  if (isStopping) return;
  isStopping = true;
  for (const child of children) child.kill("SIGTERM");
  console.log("\nTunnel et serveur arrêtés.");
  process.exit(code);
}

process.on("SIGINT", () => stopAll(0));
process.on("SIGTERM", () => stopAll(0));

const server = spawn("bun", ["run", "src/server/main.ts", "--scenario", SCENARIO, "--port", String(PORT), "--quiet"], { cwd: APP_ROOT, stdio: "inherit" });
children.push(server);
server.on("exit", (code) => stopAll(code ?? 1));

const tunnel = spawn("cloudflared", ["tunnel", "--no-autoupdate", "--url", `http://localhost:${PORT}`], { cwd: APP_ROOT });
children.push(tunnel);
tunnel.on("exit", (code) => stopAll(code ?? 1));

let isAnnounced = false;
const watchOutput = async (chunk: Buffer) => {
  const match = chunk.toString().match(TUNNEL_URL_PATTERN);
  if (!match || isAnnounced) return;
  isAnnounced = true;
  const url = match[0];
  await waitForServer();
  await fetch(`http://127.0.0.1:${PORT}/api/public-url`, { method: "POST", body: JSON.stringify({ url }), headers: { "content-type": "application/json" } }).catch(() => undefined);
  console.log(`\nAdresse publique HTTPS (valable tant que ce terminal reste ouvert) :\n  ${url}\n`);
  console.log(await terminalQr(url));
  console.log("Ctrl+C ferme le tunnel et le serveur.");
};
tunnel.stdout?.on("data", watchOutput);
tunnel.stderr?.on("data", watchOutput);

async function waitForServer(): Promise<void> {
  for (let attempt = 0; attempt < 40; attempt += 1) {
    const isUp = await fetch(`http://127.0.0.1:${PORT}/api/info`).then((response) => response.ok).catch(() => false);
    if (isUp) return;
    await Bun.sleep(250);
  }
}
