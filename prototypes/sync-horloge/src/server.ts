import page from "./index.html";
import { drawDelayMs, isProfileName, networkProfiles, seededRandom, type NetworkProfile, type Random } from "./netSim";
import { systemNowMs } from "./time";

type ConnectionData = { profile: NetworkProfile; random: Random; name: string };

type ClockReport = { type: "clock"; nodeId: string; offsetMs: number; delayMs: number; errorBoundMs: number };

export function startServer(port: number, quiet = false) {
  return Bun.serve<ConnectionData>({
    port,
    development: false,
    routes: { "/": page },
    fetch(request, server) {
      const url = new URL(request.url);
      if (url.pathname !== "/ws") return new Response("introuvable", { status: 404 });
      const profileName = url.searchParams.get("sim");
      const seed = Number(url.searchParams.get("seed") ?? Date.now());
      const data: ConnectionData = {
        profile: networkProfiles[isProfileName(profileName) ? profileName : "local"],
        random: seededRandom(seed),
        name: "?",
      };
      return server.upgrade(request, { data }) ? undefined : new Response("upgrade refusé", { status: 400 });
    },
    websocket: {
      message(socket, raw) {
        const message = JSON.parse(String(raw));
        if (message.type === "ping") return answerPing(socket, message.t0);
        if (message.type === "hello") socket.data.name = message.name ?? message.nodeId;
        if (message.type === "clock" && !quiet) logClock(socket.data.name, message);
      },
    },
  });
}

function answerPing(socket: Bun.ServerWebSocket<ConnectionData>, t0: number) {
  const { profile, random } = socket.data;
  if (profile === networkProfiles.local) return socket.send(pong(t0, systemNowMs()));
  setTimeout(() => {
    const message = pong(t0, systemNowMs());
    setTimeout(() => socket.send(message), drawDelayMs(profile.downlink, random));
  }, drawDelayMs(profile.uplink, random));
}

function pong(t0: number, t1: number): string {
  return JSON.stringify({ type: "pong", t0, t1, t2: systemNowMs() });
}

function logClock(name: string, report: ClockReport) {
  console.log(
    `[clock] ${name.padEnd(10)} offset ${report.offsetMs.toFixed(2)} ms  délai ${report.delayMs.toFixed(2)} ms  borne ±${report.errorBoundMs.toFixed(2)} ms`,
  );
}

if (import.meta.main) {
  const server = startServer(Number(process.env.PORT ?? 8787));
  console.log(`sync-horloge sur http://localhost:${server.port}`);
}
