import { join } from "node:path";
import { decodeClientMessage, encodeMessage } from "../shared/codec.ts";
import {
  PROTOCOL_VERSION,
  type ClientMessage,
  type ControlCommand,
  type FeedMessage,
  type ServerMessage,
  type SpectrumRelayMessage,
} from "../shared/protocol.ts";
import { isTokenRequired, isTokenValid } from "./access.ts";
import type { Catalogue } from "./catalogue/catalogue.ts";
import type { DroneStore } from "./drones/droneStore.ts";
import { Engine } from "./engine.ts";
import { nextLinkId, type Link } from "./link.ts";
import { Recorder, ReplayRun, attachRecorder, resolveSessionPath, sessionFileName } from "./recording.ts";
import { scenarioInfos } from "./sim/scenarios.ts";
import type { CameraStore } from "./cameras/cameraStore.ts";
import type { CapturePointStore } from "./stations/capturePointStore.ts";
import { NO_SPECTRUM_WATCH, SpectrumStream, isWatching, watchOf, type SpectrumWatch } from "./spectrum/spectrumStream.ts";

export const STEP_MS = 40;
const BROADCAST_MS = 250;
const PHONE_STATE_EVERY = 2;
const TRUTH_PERIOD_MS = 1_000;
const CONTINUOUS_FILE_MS = 30 * 60_000;
const CONTINUOUS_FILE_MIN_MESSAGES = 500;

export type ContinuousRecording = { fileMs: number; minMessages: number };

export type SocketLike = { send(data: string): unknown; close(): void };

type Role = "ui" | "phone" | "radio" | null;

export type Client = {
  socket: SocketLike;
  link: Link;
  nodeIds: Set<string>;
  role: Role;
  spectrumWatch: SpectrumWatch;
  isAuthorized: boolean;
};

export type HubOptions = {
  sessionsDir: string;
  seed?: number;
  token?: string | null;
  catalogue?: Catalogue;
  droneStore?: DroneStore;
  capturePointStore?: CapturePointStore;
  cameraStore?: CameraStore;
  observationsDir?: string | null;
  journalDir?: string | null;
  capturesDir?: string | null;
  continuousRecording?: ContinuousRecording;
};

export class Hub {
  readonly live: Engine;
  readonly clients = new Set<Client>();
  publicUrl: string | null = null;
  lanUrl: string | null = null;
  replay: ReplayRun | null = null;
  recorder: Recorder | null = null;
  private readonly sessionsDir: string;
  private readonly token: string | null;
  private readonly spectrumStream = new SpectrumStream();
  private timer: ReturnType<typeof setInterval> | null = null;
  private nextBroadcastAt = 0;
  private broadcastCount = 0;
  private nextTruthAt = 0;
  private readonly continuousRecording: ContinuousRecording;
  private isRecordingContinuously = false;
  private recordingStartedAt = 0;

  constructor(options: HubOptions) {
    this.sessionsDir = options.sessionsDir;
    this.continuousRecording = options.continuousRecording ?? { fileMs: CONTINUOUS_FILE_MS, minMessages: CONTINUOUS_FILE_MIN_MESSAGES };
    this.token = options.token ?? null;
    this.live = new Engine(() => Date.now(), options.seed ?? 1, {
      catalogue: options.catalogue,
      droneStore: options.droneStore,
      capturePointStore: options.capturePointStore,
      cameraStore: options.cameraStore,
      observationsDir: options.observationsDir,
      journalDir: options.journalDir,
      capturesDir: options.capturesDir,
    });
    this.live.listener = this.listenerFor(this.live);
  }

  get active(): Engine {
    return this.replay?.engine ?? this.live;
  }

  start(): void {
    if (this.timer) return;
    this.timer = setInterval(() => this.step(), STEP_MS);
  }

  stop(): void {
    if (this.timer) clearInterval(this.timer);
    this.timer = null;
    this.stopRecording();
    for (const client of this.clients) client.socket.close();
    this.clients.clear();
  }

  step(): void {
    const now = Date.now();
    this.live.step();
    this.replay?.step(now);
    if (this.recorder && now >= this.nextTruthAt) {
      this.nextTruthAt = now + TRUTH_PERIOD_MS;
      if (this.live.world.isEnabled) this.recorder.truth(this.live.world.truth(), now);
      this.recorder.flush();
    }
    if (this.isRecordingFileComplete(now)) this.rotateRecording();
    if (now >= this.nextBroadcastAt) {
      this.nextBroadcastAt = now + BROADCAST_MS;
      this.broadcastState();
    }
  }

  open(socket: SocketLike): Client {
    const client: Client = {
      socket,
      nodeIds: new Set(),
      role: null,
      spectrumWatch: NO_SPECTRUM_WATCH,
      isAuthorized: !isTokenRequired(this.token),
      link: {
        linkId: nextLinkId("ws"),
        origin: "socket",
        send: (message: ServerMessage) => this.sendTo(client, message),
      },
    };
    this.clients.add(client);
    return client;
  }

  close(client: Client): void {
    this.clients.delete(client);
    this.live.disconnect(client.link);
  }

  receiveRaw(client: Client, raw: string): void {
    const decoded = decodeClientMessage(raw);
    if (!decoded.ok) {
      this.sendTo(client, { type: "error", reason: decoded.reason });
      return;
    }
    this.receive(client, decoded.message);
  }

  receive(client: Client, message: ClientMessage): void {
    if (!client.isAuthorized && !this.authorize(client, message)) return;
    if (message.type === "control") {
      const isHandled = this.control(message.command, client);
      if (!isHandled) this.sendTo(client, { type: "error", reason: `commande refusée : ${message.command.action}` });
      if (isHandled) this.broadcastState();
      return;
    }
    if (message.type === "hello") this.greet(client, message);
    const isAccepted = this.live.receive(client.link, message);
    if (!isAccepted) this.sendTo(client, { type: "error", reason: `message ${message.type} ignoré : envoyer hello d'abord pour ${"nodeId" in message ? message.nodeId : "ce nœud"}` });
  }

  control(command: ControlCommand, client: Client | null): boolean {
    switch (command.action) {
      case "startRecording":
        this.startRecording();
        return true;
      case "stopRecording":
        this.isRecordingContinuously = false;
        this.stopRecording();
        return true;
      case "startReplay":
        return this.startReplay(command.file, command.speed);
      case "stopReplay":
        this.stopReplay();
        return true;
      case "pauseReplay":
        if (!this.replay) return false;
        this.replay.isPaused = command.isPaused;
        return true;
      case "issueOrder": {
        const result = this.live.issueOrder(command, client ? firstNodeId(client) : null);
        if (!result.ok && client) this.sendTo(client, { type: "error", reason: `ordre refusé : ${result.reason}` });
        return true;
      }
      case "setCapturePoint": {
        const result = this.live.setCapturePoint(command.point, client ? firstNodeId(client) : null);
        if (!result.ok && client) this.sendTo(client, { type: "error", reason: `point de capture refusé : ${result.reason}` });
        return true;
      }
      case "clearCapturePoint": {
        const result = this.live.clearCapturePoint(command.targetNodeId, client ? firstNodeId(client) : null);
        if (!result.ok && client) this.sendTo(client, { type: "error", reason: `effacement refusé : ${result.reason}` });
        return true;
      }
      case "setCamera": {
        const result = this.live.setCamera(command.camera, client ? firstNodeId(client) : null);
        if (!result.ok && client) this.sendTo(client, { type: "error", reason: `caméra refusée : ${result.reason}` });
        return true;
      }
      case "removeCamera": {
        const result = this.live.removeCamera(command.cameraId, client ? firstNodeId(client) : null);
        if (!result.ok && client) this.sendTo(client, { type: "error", reason: `retrait refusé : ${result.reason}` });
        return true;
      }
      case "watchSpectrum":
        if (!client) return false;
        client.spectrumWatch = watchOf(command.nodeIds);
        for (const frame of this.spectrumStream.latestFor(client.spectrumWatch, Date.now())) this.sendTo(client, frame);
        return true;
      case "setFusionParams":
      case "resetTracks":
        return this.active.control(command);
      default:
        return this.live.control(command);
    }
  }

  startContinuousRecording(): string {
    this.isRecordingContinuously = true;
    return this.startRecording();
  }

  private isRecordingFileComplete(now: number): boolean {
    if (!this.isRecordingContinuously || !this.recorder) return false;
    const { fileMs, minMessages } = this.continuousRecording;
    return now - this.recordingStartedAt >= fileMs && this.recorder.messageCount >= minMessages;
  }

  private rotateRecording(): void {
    this.stopRecording();
    this.startRecording();
  }

  startRecording(): string {
    if (this.recorder) return this.recorder.file;
    this.recordingStartedAt = Date.now();
    const file = join(this.sessionsDir, sessionFileName(new Date()));
    this.recorder = new Recorder(file, {
      startedAt: Date.now(),
      scenarioId: this.live.world.scenarioId,
      center: this.live.world.center,
    });
    attachRecorder(this.live, this.recorder);
    for (const record of this.live.registry.all()) {
      if (!record.link || !record.isOnline) continue;
      this.recorder.message(
        record.link,
        {
          type: "hello",
          nodeId: record.nodeId,
          name: record.name,
          kind: record.kind,
          ...(record.pairedWith ? { pairedWith: record.pairedWith } : {}),
          ...(record.agentClass ? { agentClass: record.agentClass } : {}),
          caps: record.caps,
        },
        Date.now(),
      );
      if (record.pose && !record.pairedWith) this.recorder.message(record.link, record.pose, Date.now());
    }
    this.live.events.add("info", `Enregistrement démarré : ${file.split("/").pop()}`);
    return file;
  }

  stopRecording(): void {
    if (!this.recorder) return;
    this.recorder.flush();
    this.live.events.add("info", `Enregistrement arrêté : ${this.recorder.messageCount} messages`);
    this.recorder = null;
    this.live.listener = this.listenerFor(this.live);
  }

  startReplay(file: string, speed: number): boolean {
    try {
      const run = new ReplayRun(resolveSessionPath(this.sessionsDir, file), speed);
      run.engine.listener = this.listenerFor(run.engine);
      run.engine.useCameras(this.live.cameras);
      this.replay = run;
      this.spectrumStream.clear();
      this.live.events.add("info", `Rejeu lancé : ${run.file}`);
      return true;
    } catch (error) {
      this.live.events.add("warning", `Rejeu impossible : ${(error as Error).message}`);
      return false;
    }
  }

  stopReplay(): void {
    if (!this.replay) return;
    this.replay = null;
    this.spectrumStream.clear();
    this.live.events.add("info", "Rejeu arrêté, retour au direct");
  }

  info(): Record<string, unknown> {
    return {
      name: "app-tactique",
      version: "0.1.0",
      protocol: PROTOCOL_VERSION,
      publicUrl: this.publicUrl,
      lanUrl: this.lanUrl,
      scenarios: scenarioInfos(),
      scenarioId: this.live.world.scenarioId,
      isReplaying: this.replay !== null,
      clients: this.clients.size,
    };
  }

  broadcastState(): void {
    if (this.clients.size === 0) return;
    this.broadcastCount += 1;
    const state = this.active.state();
    const payload = encodeMessage({
      ...state,
      ...(this.replay ? { replay: this.replay.status() } : {}),
      recording: { file: this.recorder?.file.split("/").pop() ?? null, messageCount: this.recorder?.messageCount ?? 0 },
    });
    for (const client of this.clients) {
      const isPhoneTurn = client.role === "phone" && this.broadcastCount % PHONE_STATE_EVERY === 0;
      if (client.role === "ui" || isPhoneTurn) client.socket.send(payload);
    }
  }

  private authorize(client: Client, message: ClientMessage): boolean {
    if (message.type === "hello" && isTokenValid(this.token, message.token)) {
      client.isAuthorized = true;
      return true;
    }
    if (message.type === "hello") {
      this.sendTo(client, { type: "error", reason: "jeton refusé : connexion fermée" });
      this.clients.delete(client);
      client.socket.close();
      return false;
    }
    this.sendTo(client, { type: "error", reason: "jeton requis : envoyer hello avec token d'abord" });
    return false;
  }

  private greet(client: Client, hello: Extract<ClientMessage, { type: "hello" }>): void {
    client.nodeIds.add(hello.nodeId);
    const rank: Record<Exclude<Role, null>, number> = { ui: 3, phone: 2, radio: 1 };
    const role: Exclude<Role, null> = hello.kind === "ui" ? "ui" : hello.kind === "phone" ? "phone" : "radio";
    if (!client.role || rank[role] > rank[client.role]) client.role = role;
    if (role === "radio") return;
    this.sendTo(client, {
      type: "welcome",
      nodeId: hello.nodeId,
      serverT: Date.now(),
      protocol: PROTOCOL_VERSION,
      publicUrl: this.publicUrl ?? this.lanUrl,
      scenarios: scenarioInfos(),
    });
  }

  private listenerFor(engine: Engine): Engine["listener"] {
    return {
      spectrum: (message) => {
        if (engine === this.active) this.relaySpectrum(message);
      },
      feed: (message, pairedWith) => {
        if (engine === this.active) this.relayFeed(message, pairedWith);
      },
    };
  }

  private relaySpectrum(message: SpectrumRelayMessage): void {
    if (!this.spectrumStream.admit(message, Date.now())) return;
    for (const client of this.clients) {
      if (isWatching(client.spectrumWatch, message.nodeId)) this.sendTo(client, message);
    }
  }

  private relayFeed(message: FeedMessage, pairedWith: string | null): void {
    for (const client of this.clients) {
      const isOwner = client.nodeIds.has(message.nodeId) || (pairedWith !== null && client.nodeIds.has(pairedWith));
      if (client.role === "ui" || (client.role === "phone" && isOwner)) this.sendTo(client, message);
    }
  }

  private sendTo(client: Client, message: ServerMessage): void {
    try {
      client.socket.send(encodeMessage(message));
    } catch {
      this.clients.delete(client);
    }
  }
}

function firstNodeId(client: Client): string | null {
  return client.nodeIds.values().next().value ?? null;
}
