import { ClockSync, schedulePings, type PongMessage } from "./clockSync";
import { networkProfiles, systematicAsymmetryMs, type ProfileName } from "./netSim";
import { startServer } from "./server";
import { simulatedClock } from "./time";

type BenchConfig = { pings: number; intervalMs: number; windowSize: number; skewMs: number; driftPpm: number; warmup: number };

type ProfileResult = {
  profile: ProfileName;
  rttP50: number;
  rttP95: number;
  rawErrorP50: number;
  rawErrorP95: number;
  filteredErrorP50: number;
  filteredErrorP95: number;
  filteredErrorMax: number;
  meanBound: number;
  withinBound: number;
  asymmetryMs: number;
};

const config: BenchConfig = {
  pings: Number(process.env.PINGS ?? 300),
  intervalMs: Number(process.env.INTERVAL_MS ?? 100),
  windowSize: 30,
  skewMs: -1234.5,
  driftPpm: 40,
  warmup: 8,
};

function percentile(values: number[], fraction: number): number {
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.min(sorted.length - 1, Math.floor(fraction * sorted.length))] ?? NaN;
}

function runProfile(port: number, profile: ProfileName, seed: number): Promise<ProfileResult> {
  const clock = simulatedClock(config.skewMs, config.driftPpm);
  const sync = new ClockSync({ windowSize: config.windowSize, windowMs: config.windowSize * config.intervalMs * 1.5 });
  const rtts: number[] = [];
  const rawErrors: number[] = [];
  const filteredErrors: number[] = [];
  const bounds: number[] = [];
  let inside = 0;

  return new Promise((resolve) => {
    const socket = new WebSocket(`ws://localhost:${port}/ws?sim=${profile}&seed=${seed}`);
    let stop = () => {};
    socket.onopen = () => {
      socket.send(JSON.stringify({ type: "hello", nodeId: `bench-${profile}`, name: profile, kind: "sim" }));
      stop = schedulePings(() => socket.send(JSON.stringify(sync.makePing(clock.now()))), {
        burstCount: 0,
        burstIntervalMs: config.intervalMs,
        intervalMs: config.intervalMs,
      });
    };
    socket.onmessage = (event) => {
      const pong = JSON.parse(String(event.data)) as PongMessage;
      const sample = sync.onPong(pong, clock.now());
      const estimate = sync.estimate();
      if (!sample || !estimate) return;
      const truth = clock.trueOffsetMs();
      rtts.push(sample.delayMs);
      rawErrors.push(Math.abs(sample.offsetMs - truth));
      if (rtts.length > config.warmup) {
        const error = Math.abs(estimate.offsetMs - truth);
        filteredErrors.push(error);
        bounds.push(estimate.errorBoundMs);
        if (error <= estimate.errorBoundMs + 0.05) inside += 1;
      }
      if (rtts.length < config.pings) return;
      stop();
      socket.close();
      resolve({
        profile,
        rttP50: percentile(rtts, 0.5),
        rttP95: percentile(rtts, 0.95),
        rawErrorP50: percentile(rawErrors, 0.5),
        rawErrorP95: percentile(rawErrors, 0.95),
        filteredErrorP50: percentile(filteredErrors, 0.5),
        filteredErrorP95: percentile(filteredErrors, 0.95),
        filteredErrorMax: Math.max(...filteredErrors),
        meanBound: bounds.reduce((sum, value) => sum + value, 0) / bounds.length,
        withinBound: inside / filteredErrors.length,
        asymmetryMs: systematicAsymmetryMs(networkProfiles[profile]),
      });
    };
  });
}

function formatRow(result: ProfileResult): string {
  const ms = (value: number) => value.toFixed(2).padStart(7);
  return [
    result.profile.padEnd(11),
    ms(result.rttP50),
    ms(result.rttP95),
    ms(result.rawErrorP50),
    ms(result.rawErrorP95),
    ms(result.filteredErrorP50),
    ms(result.filteredErrorP95),
    ms(result.filteredErrorMax),
    ms(result.meanBound),
    `${(result.withinBound * 100).toFixed(0).padStart(4)} %`,
    ms(result.asymmetryMs),
  ].join(" | ");
}

const server = startServer(0, true);
const profiles = Object.keys(networkProfiles) as ProfileName[];
console.log(
  `banc : ${config.pings} pings par profil, toutes les ${config.intervalMs} ms, fenêtre ${config.windowSize}, horloge nœud décalée de ${config.skewMs} ms et dérive ${config.driftPpm} ppm`,
);
const results = await Promise.all(profiles.map((profile, index) => runProfile(server.port!, profile, 1000 + index)));
console.log(
  ["profil".padEnd(11), "RTT p50", "RTT p95", "brut p50", "brut p95", "filt p50", "filt p95", "filt max", " borne", "dans borne", "asym th."].join(" | "),
);
results.forEach((result) => console.log(formatRow(result)));
await Bun.write(new URL(`../resultats/bench-${config.intervalMs}ms.json`, import.meta.url), JSON.stringify({ config, results }, null, 2));
server.stop(true);
