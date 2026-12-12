import type { HeardCounts, PoseMessage, SightingsMessage } from "../../shared/protocol.ts";
import type { EmitterQuery, ObservationsResponse, ObservationsSummary } from "../../shared/observations.ts";
import type { EventLog } from "../events.ts";
import { EmitterIndex } from "./emitterIndex.ts";
import { MAX_JOURNAL_BYTES_PER_DAY, ObservationJournal, dayOf, fileNameOf } from "./observationJournal.ts";

export type SightingsSource = { nodeId: string; name: string; pose: PoseMessage | null };

export type PurgeResult = { emitters: number; files: number };

export class ObservationBook {
  readonly index: EmitterIndex;
  readonly journal: ObservationJournal | null;
  private readonly events: EventLog;
  private readonly now: () => number;

  constructor(events: EventLog, now: () => number, options: { directory?: string | null; index?: EmitterIndex; maxBytesPerDay?: number } = {}) {
    this.events = events;
    this.now = now;
    this.index = options.index ?? new EmitterIndex();
    this.journal = options.directory
      ? new ObservationJournal(options.directory, {
          maxBytesPerDay: options.maxBytesPerDay,
          onFull: (day, maxBytes) => events.add("warning", `Journal d'écoute du ${day} plein (${Math.round(maxBytes / 1024 / 1024)} Mo) : plus rien n'est écrit sur le disque ce jour-là`),
          onError: (error) => events.add("warning", `Journal d'écoute : écriture impossible (${error.message})`),
        })
      : null;
  }

  record(message: SightingsMessage, source: SightingsSource): void {
    const receivedAt = this.now();
    const pose = source.pose;
    const observer = pose ? { lat: pose.lat, lon: pose.lon, accM: pose.accM ?? null } : null;
    this.index.add(message, { nodeId: source.nodeId, name: source.name, pose: observer, receivedAt });
    this.journal?.append(
      { receivedT: receivedAt, nodeId: source.nodeId, nodeName: source.name, observer, t: message.t, wifi: message.wifi ?? [], ble: message.ble ?? [] },
      receivedAt,
    );
  }

  counts(): HeardCounts {
    return this.index.counts();
  }

  summary(): ObservationsSummary {
    const counts = this.counts();
    const now = this.now();
    const journal = this.journal?.status(now) ?? { day: dayOf(now), file: fileNameOf(dayOf(now)), bytes: 0, maxBytes: MAX_JOURNAL_BYTES_PER_DAY, isFull: false };
    return { ...counts, total: counts.wifi + counts.ble, journal };
  }

  query(query: EmitterQuery): ObservationsResponse {
    return { summary: this.summary(), ...this.index.query(query) };
  }

  async purge(): Promise<PurgeResult> {
    const emitters = this.index.clear();
    const files = (await this.journal?.purge()) ?? 0;
    this.events.add("info", `Journal d'écoute purgé : ${emitters} émetteur${emitters > 1 ? "s" : ""} oublié${emitters > 1 ? "s" : ""}, ${files} fichier${files > 1 ? "s" : ""} effacé${files > 1 ? "s" : ""}`, { kind: "purge" });
    return { emitters, files };
  }
}
