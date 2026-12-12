import { appendFileSync, existsSync, mkdirSync, readFileSync, readdirSync, statSync, writeFileSync } from "node:fs";
import { basename, join } from "node:path";
import { decodeClientMessage } from "../shared/codec.ts";
import type { ClientMessage, LatLon, ReplayStatus, SimEmitterState } from "../shared/protocol.ts";
import { Engine } from "./engine.ts";
import type { Link } from "./link.ts";

export const SESSION_FORMAT_VERSION = 1;

export type SessionLine =
  | { kind: "header"; version: number; startedAt: number; scenarioId: string | null; center: LatLon }
  | { kind: "msg"; t: number; linkId: string; origin: Link["origin"]; message: ClientMessage }
  | { kind: "close"; t: number; linkId: string }
  | { kind: "truth"; t: number; emitters: SimEmitterState[] };

export class Recorder {
  readonly file: string;
  messageCount = 0;
  private buffer: string[] = [];

  constructor(file: string, header: Omit<Extract<SessionLine, { kind: "header" }>, "kind" | "version">) {
    this.file = file;
    mkdirSync(join(file, ".."), { recursive: true });
    writeFileSync(file, `${JSON.stringify({ kind: "header", version: SESSION_FORMAT_VERSION, ...header })}\n`);
  }

  message(link: Link, message: ClientMessage, t: number): void {
    this.messageCount += 1;
    this.push({ kind: "msg", t, linkId: link.linkId, origin: link.origin, message });
  }

  close(link: Link, t: number): void {
    this.push({ kind: "close", t, linkId: link.linkId });
  }

  truth(emitters: SimEmitterState[], t: number): void {
    this.push({ kind: "truth", t, emitters });
  }

  flush(): void {
    if (this.buffer.length === 0) return;
    appendFileSync(this.file, this.buffer.join(""));
    this.buffer = [];
  }

  private push(line: SessionLine): void {
    this.buffer.push(`${JSON.stringify(line)}\n`);
    if (this.buffer.length > 500) this.flush();
  }
}

export function attachRecorder(engine: Engine, recorder: Recorder): void {
  const previous = engine.listener;
  engine.listener = {
    ...previous,
    received(link, message, at) {
      previous.received?.(link, message, at);
      recorder.message(link, message, at);
    },
    closed(link, at) {
      previous.closed?.(link, at);
      recorder.close(link, at);
    },
  };
}

export function parseSession(text: string): SessionLine[] {
  const lines: SessionLine[] = [];
  for (const raw of text.split("\n")) {
    if (!raw.trim()) continue;
    const parsed = JSON.parse(raw) as SessionLine;
    if (parsed.kind === "msg") {
      const decoded = decodeClientMessage(JSON.stringify(parsed.message));
      if (!decoded.ok) continue;
    }
    lines.push(parsed);
  }
  return lines;
}

export function listSessions(directory: string): { file: string; sizeBytes: number; modifiedAt: number }[] {
  if (!existsSync(directory)) return [];
  return readdirSync(directory)
    .filter((name) => name.endsWith(".jsonl"))
    .map((name) => {
      const stats = statSync(join(directory, name));
      return { file: name, sizeBytes: stats.size, modifiedAt: stats.mtimeMs };
    })
    .sort((a, b) => b.modifiedAt - a.modifiedAt);
}

export function resolveSessionPath(directory: string, file: string): string {
  const candidate = existsSync(file) && file.endsWith(".jsonl") ? file : join(directory, basename(file));
  if (!existsSync(candidate)) throw new Error(`session introuvable : ${file}`);
  return candidate;
}

export class ReplayRun {
  readonly file: string;
  readonly engine: Engine;
  readonly durationMs: number;
  speed: number;
  isPaused = false;
  positionMs = 0;
  private readonly startedAt: number;
  private readonly lines: SessionLine[];
  private cursor = 0;
  private lastRealAt: number | null = null;
  private readonly links = new Map<string, Link>();

  constructor(path: string, speed: number) {
    this.file = basename(path);
    this.lines = parseSession(readFileSync(path, "utf8"));
    const header = this.lines.find((line) => line.kind === "header");
    const timed = this.lines.filter((line): line is Exclude<SessionLine, { kind: "header" }> => line.kind !== "header");
    this.startedAt = header?.kind === "header" ? header.startedAt : (timed[0]?.t ?? 0);
    this.durationMs = Math.max(0, (timed.at(-1)?.t ?? this.startedAt) - this.startedAt);
    this.speed = speed > 0 ? speed : 1;
    this.engine = new Engine(() => this.startedAt + this.positionMs, 99);
    this.engine.world.isEnabled = false;
    this.engine.world.scenarioId = header?.kind === "header" ? header.scenarioId : null;
    if (header?.kind === "header") this.engine.world.center = header.center;
    this.engine.truthOverride = [];
    this.engine.events.add("info", `Rejeu de ${this.file} (${Math.round(this.durationMs / 1000)} s)`);
  }

  get isFinished(): boolean {
    return this.cursor >= this.lines.length;
  }

  step(realNow: number): void {
    const elapsed = this.lastRealAt === null ? 0 : realNow - this.lastRealAt;
    this.lastRealAt = realNow;
    if (!this.isPaused) this.positionMs = Math.min(this.durationMs, this.positionMs + elapsed * this.speed);
    const limit = this.startedAt + this.positionMs;
    while (this.cursor < this.lines.length) {
      const line = this.lines[this.cursor]!;
      if (line.kind !== "header" && line.t > limit) break;
      this.apply(line);
      this.cursor += 1;
    }
    this.engine.step();
    if (this.isFinished && !this.isPaused) {
      this.isPaused = true;
      this.engine.events.add("info", "Fin du rejeu");
    }
  }

  status(): ReplayStatus {
    return {
      isReplaying: true,
      file: this.file,
      positionMs: Math.round(this.positionMs),
      durationMs: this.durationMs,
      speed: this.speed,
      isPaused: this.isPaused,
    };
  }

  private apply(line: SessionLine): void {
    if (line.kind === "msg") this.engine.receive(this.linkFor(line.linkId, line.origin), line.message);
    if (line.kind === "close") this.engine.disconnect(this.linkFor(line.linkId, "replay"));
    if (line.kind === "truth") this.engine.truthOverride = line.emitters;
  }

  private linkFor(linkId: string, origin: Link["origin"]): Link {
    const existing = this.links.get(linkId);
    if (existing) return existing;
    const link: Link = { linkId: `replay-${linkId}`, origin, send: () => undefined };
    this.links.set(linkId, link);
    return link;
  }
}

export function sessionFileName(now: Date): string {
  const pad = (value: number) => String(value).padStart(2, "0");
  return `session-${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}.jsonl`;
}
