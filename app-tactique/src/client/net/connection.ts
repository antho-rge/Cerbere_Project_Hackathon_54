import { ClockSync } from "../../shared/clockSync.ts";
import { decodeServerMessage, encodeMessage } from "../../shared/codec.ts";
import type { ClientMessage, ControlCommand, HelloMessage, ServerMessage } from "../../shared/protocol.ts";
import type { AppStore } from "../state/appState.ts";

const RECONNECT_STEPS_MS = [500, 1000, 2000, 4000, 8000];
const FAST_PING_COUNT = 6;
const FAST_PING_MS = 700;
const SLOW_PING_MS = 8000;
const QUICK_CLOSE_MS = 2000;
const QUICK_CLOSES_FOR_REFUSAL = 2;

export type HelloFactory = () => HelloMessage;

export class Connection {
  private socket: WebSocket | null = null;
  private attempt = 0;
  private pingCount = 0;
  private quickCloseCount = 0;
  private openedAt = 0;
  private hasHeardBack = false;
  private pingTimer: ReturnType<typeof setTimeout> | null = null;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private readonly clock = new ClockSync();
  private readonly listeners = new Set<(message: ServerMessage) => void>();

  constructor(
    private readonly store: AppStore,
    private readonly makeHello: HelloFactory,
    private readonly url: string = defaultSocketUrl(),
  ) {}

  start(): void {
    this.open();
    window.addEventListener("online", () => this.reconnectNow());
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible" && this.socket?.readyState !== WebSocket.OPEN) this.reconnectNow();
    });
  }

  onMessage(listener: (message: ServerMessage) => void): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  send(message: ClientMessage): boolean {
    if (this.socket?.readyState !== WebSocket.OPEN) return false;
    this.socket.send(encodeMessage(message));
    return true;
  }

  control(command: ControlCommand): boolean {
    return this.send({ type: "control", command });
  }

  serverNow(): number {
    return this.clock.toServerTime(Date.now());
  }

  resendHello(): void {
    this.send(this.makeHello());
  }

  private open(): void {
    this.store.set({ connection: "connexion", reconnectInMs: null });
    const socket = new WebSocket(this.url);
    this.socket = socket;
    socket.addEventListener("open", () => {
      this.attempt = 0;
      this.openedAt = Date.now();
      this.hasHeardBack = false;
      this.pingCount = 0;
      this.store.set({ connection: "ouvert", lastError: null });
      this.send(this.makeHello());
      this.schedulePing(0);
    });
    socket.addEventListener("message", (event) => this.receive(String(event.data)));
    socket.addEventListener("close", () => this.handleClose(socket));
    socket.addEventListener("error", () => this.store.set({ lastError: "Serveur injoignable" }));
  }

  private receive(raw: string): void {
    const decoded = decodeServerMessage(raw);
    if (!decoded.ok) return;
    const message = decoded.message;
    this.hasHeardBack = true;
    this.quickCloseCount = 0;
    if (message.type === "pong") this.handlePong(message);
    for (const listener of this.listeners) listener(message);
  }

  private handlePong(message: Extract<ServerMessage, { type: "pong" }>): void {
    const estimate = this.clock.addPong(message, Date.now());
    if (!estimate) return;
    this.store.set({ clock: estimate });
    this.send({ type: "clock", nodeId: this.store.get().selfNodeId, offsetMs: estimate.offsetMs, delayMs: estimate.delayMs });
  }

  private schedulePing(delayMs: number): void {
    if (this.pingTimer) clearTimeout(this.pingTimer);
    this.pingTimer = setTimeout(() => {
      if (!this.send({ type: "ping", t0: Date.now() })) return;
      this.pingCount += 1;
      this.schedulePing(this.pingCount < FAST_PING_COUNT ? FAST_PING_MS : SLOW_PING_MS);
    }, delayMs);
  }

  private handleClose(socket: WebSocket): void {
    if (socket !== this.socket) return;
    if (this.pingTimer) clearTimeout(this.pingTimer);
    const isQuickRefusal = this.openedAt > 0 && !this.hasHeardBack && Date.now() - this.openedAt < QUICK_CLOSE_MS;
    this.quickCloseCount = isQuickRefusal ? this.quickCloseCount + 1 : 0;
    if (this.quickCloseCount >= QUICK_CLOSES_FOR_REFUSAL) this.store.set({ isAuthRefused: true });
    this.openedAt = 0;
    const waitMs = RECONNECT_STEPS_MS[Math.min(this.attempt, RECONNECT_STEPS_MS.length - 1)] ?? 8000;
    this.attempt += 1;
    this.store.set({ connection: "coupe", reconnectInMs: waitMs });
    this.reconnectTimer = setTimeout(() => this.open(), waitMs);
  }

  private reconnectNow(): void {
    if (this.socket?.readyState === WebSocket.OPEN || this.socket?.readyState === WebSocket.CONNECTING) return;
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    this.open();
  }
}

function defaultSocketUrl(): string {
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${location.host}/ws`;
}
