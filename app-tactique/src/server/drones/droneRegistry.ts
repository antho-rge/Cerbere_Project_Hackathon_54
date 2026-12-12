import { bandOfFrequency } from "../../shared/bands.ts";
import { distanceM } from "../../shared/geo.ts";
import type { AnnouncedDrone, DroneRecord, Signature, TrackState } from "../../shared/protocol.ts";
import type { Catalogue } from "../catalogue/catalogue.ts";
import { identifyProtocol, type ProtocolEvidence } from "../catalogue/identifyProtocol.ts";
import type { EventLog } from "../events.ts";
import { isLocallyAdministered } from "./droneBases.ts";
import { addAnnouncedEvidence, addTrackEvidence, emptyEvidence, mergeEvidence } from "./droneEvidence.ts";
import { bestEstimate, cleanCustomName, hasLiveEvidence, materialKey, newDroneRecord, refreshDroneRecord, type LiveView } from "./droneRecord.ts";
import type { DroneStore } from "./droneStore.ts";

export const MIN_COHERENCE_GATE_M = 150;
export const COHERENCE_CEP_FACTOR = 1.5;
const ANNOUNCED_RADIUS_M = 50;
const BAND_TRACK_READY_MS = 15_000;
const RESAVE_EVERY_MS = 30_000;
const MAX_ENTRIES = 2_000;
const STATE_LIMIT = 100;

export type DroneSnapshot = {
  tracks: TrackState[];
  announced: AnnouncedDrone[];
  isSimulatedNode(nodeId: string): boolean | null;
};

type DroneEntry = {
  record: DroneRecord;
  customName: string | null;
  evidence: ProtocolEvidence;
  view: LiveView;
  savedKey: string;
  savedAt: number;
};

type Anchor = { lat: number; lon: number; radiusM: number };

export class DroneRegistry {
  private readonly entries = new Map<string, DroneEntry>();
  private readonly owners = new Map<string, string>();
  private readonly nodeOrigins = new Map<string, boolean>();
  private readonly store: DroneStore;
  private readonly events: EventLog;
  private readonly now: () => number;
  private catalogue: Catalogue;
  private counter = 0;

  constructor(store: DroneStore, catalogue: Catalogue, events: EventLog, now: () => number) {
    this.store = store;
    this.catalogue = catalogue;
    this.events = events;
    this.now = now;
    for (const stored of store.load()) {
      const record: DroneRecord = { ...stored.record, status: "perdu", trackIds: [] };
      const evidence = { ...stored.evidence, signatures: [], freqsHz: [] };
      this.entries.set(record.droneId, { record, customName: stored.customName, evidence, view: emptyView(), savedKey: materialKey(record), savedAt: 0 });
      this.counter = Math.max(this.counter, numberOf(record.droneId));
    }
  }

  step(snapshot: DroneSnapshot): void {
    const now = this.now();
    for (const entry of this.entries.values()) entry.view = emptyView();
    this.dropVanishedOwners(snapshot.tracks);
    for (const track of snapshot.tracks.filter(isIdentifiedTrack)) this.attachTrack(this.entryForIdentifiedTrack(track), track);
    for (const announced of snapshot.announced) this.attachAnnounced(announced, snapshot.tracks);
    for (const track of snapshot.tracks.filter((candidate) => !isIdentifiedTrack(candidate))) this.placeBandTrack(track, now);
    this.absorbAnonymousEntries();
    for (const entry of this.entries.values()) this.refresh(entry, snapshot, now);
    this.trimEntries();
    this.persist(now);
  }

  records(limit = Infinity): DroneRecord[] {
    return [...this.entries.values()]
      .map((entry) => entry.record)
      .sort((a, b) => b.lastSeenT - a.lastSeenT || b.firstSeenT - a.firstSeenT)
      .slice(0, limit);
  }

  stateRecords(): DroneRecord[] {
    return this.records(STATE_LIMIT);
  }

  rename(droneId: string, name: string): boolean {
    const entry = this.entries.get(droneId);
    if (!entry || typeof name !== "string") return false;
    entry.customName = cleanCustomName(name);
    entry.record = { ...entry.record, name: entry.customName ?? entry.record.name };
    this.save([entry], this.now());
    this.events.add("info", `Registre : ${droneId} renommé « ${entry.record.name} »`);
    return true;
  }

  clear(): void {
    this.entries.clear();
    this.owners.clear();
    this.store.clear();
    this.events.add("info", "Registre des drones vidé", { kind: "purge" });
  }

  forgetLiveTracks(): void {
    this.owners.clear();
  }

  useCatalogue(catalogue: Catalogue): void {
    this.catalogue = catalogue;
  }

  private dropVanishedOwners(tracks: TrackState[]): void {
    const liveIds = new Set(tracks.map((track) => track.trackId));
    for (const trackId of [...this.owners.keys()]) if (!liveIds.has(trackId)) this.owners.delete(trackId);
  }

  private entryForIdentifiedTrack(track: TrackState): DroneEntry {
    return this.ownerOf(track.trackId) ?? this.findByIdentity(track.uasId ?? null, track.mac ?? null, track.ssid ?? null) ?? this.create(track.label ?? track.uasId ?? track.mac ?? null);
  }

  private attachAnnounced(announced: AnnouncedDrone, tracks: TrackState[]): void {
    const linked = announced.trackId ? tracks.find((track) => track.trackId === announced.trackId) : undefined;
    const linkedOwner = linked && isIdentifiedTrack(linked) ? this.ownerOf(linked.trackId) : undefined;
    const entry = linkedOwner ?? this.findByIdentity(announced.uasId, announced.mac) ?? this.create(announced.uasId);
    entry.view.announced = announced;
    addAnnouncedEvidence(entry.evidence, announced);
  }

  private placeBandTrack(track: TrackState, now: number): void {
    const owner = this.ownerOf(track.trackId);
    if (owner) {
      if (!owner.view.tracks.includes(track)) owner.view.tracks.push(track);
      return;
    }
    const isReady = track.estimate !== null || now - (track.firstSeenT ?? now) >= BAND_TRACK_READY_MS;
    if (!isReady || track.status === "lost") return;
    const target = this.coherentIdentity(track);
    if (target) this.events.add("info", `Registre : piste ${track.trackId} rattachée à ${target.record.droneId} (${target.record.name})`, { kind: "drone-track-attached", trackId: track.trackId, droneId: target.record.droneId });
    this.attachTrack(target ?? this.create(null), track);
  }

  private absorbAnonymousEntries(): void {
    for (const entry of [...this.entries.values()]) {
      if (!isAnonymous(entry)) continue;
      const located = entry.view.tracks.filter((track) => track.estimate && track.status !== "lost");
      const target = located.map((track) => this.coherentIdentity(track)).find((candidate) => candidate !== null);
      if (target) this.merge(entry, target);
    }
  }

  private coherentIdentity(track: TrackState): DroneEntry | null {
    const estimate = track.estimate;
    if (!estimate) return null;
    const candidates = [...this.entries.values()]
      .filter((entry) => !isAnonymous(entry) && hasLiveEvidence(entry.view) && this.isCompatible(entry, track))
      .flatMap((entry) => {
        const anchor = anchorOf(entry.view);
        if (!anchor) return [];
        const distance = distanceM(estimate.lat, estimate.lon, anchor.lat, anchor.lon);
        const gate = Math.max(MIN_COHERENCE_GATE_M, COHERENCE_CEP_FACTOR * Math.hypot(estimate.cep90M, anchor.radiusM));
        return distance <= gate ? [{ entry, distance }] : [];
      })
      .sort((a, b) => a.distance - b.distance);
    return candidates[0]?.entry ?? null;
  }

  private isCompatible(entry: DroneEntry, track: TrackState): boolean {
    if (track.signature === "unknown") return true;
    const signatures = knownSignatures(entry, this.catalogue);
    if (signatures.length > 0) return signatures.includes(track.signature);
    const band = bandOfFrequency(track.freqHz)?.bandId;
    return entry.evidence.freqsHz.some((freqHz) => bandOfFrequency(freqHz)?.bandId === band);
  }

  private attachTrack(entry: DroneEntry, track: TrackState): void {
    this.owners.set(track.trackId, entry.record.droneId);
    if (!entry.view.tracks.includes(track)) entry.view.tracks.push(track);
    addTrackEvidence(entry.evidence, track);
  }

  private merge(from: DroneEntry, into: DroneEntry): void {
    for (const track of from.view.tracks) this.attachTrack(into, track);
    mergeEvidence(into.evidence, from.evidence);
    into.record = {
      ...into.record,
      firstSeenT: Math.min(into.record.firstSeenT, from.record.firstSeenT),
      trackIds: [...new Set([...into.record.trackIds, ...from.record.trackIds])],
      sources: [...new Set([...into.record.sources, ...from.record.sources])],
      seenBy: [...new Set([...into.record.seenBy, ...from.record.seenBy])],
    };
    this.entries.delete(from.record.droneId);
    this.store.remove([from.record.droneId]);
    this.events.add("info", `Registre : ${from.record.droneId} fusionné dans ${into.record.droneId} (${into.record.name}), même drone`, { kind: "drone-merged", droneId: into.record.droneId });
  }

  private create(hint: string | null): DroneEntry {
    this.counter += 1;
    const now = this.now();
    const record = newDroneRecord(`d-${this.counter}`, now);
    const entry: DroneEntry = { record, customName: null, evidence: emptyEvidence(), view: emptyView(), savedKey: "", savedAt: 0 };
    this.entries.set(record.droneId, entry);
    this.events.add("detection", `Registre : nouveau drone ${record.droneId}${hint ? ` (${hint})` : ""}`, { kind: "drone-first-seen", droneId: record.droneId });
    return entry;
  }

  private refresh(entry: DroneEntry, snapshot: DroneSnapshot, now: number): void {
    const previousStatus = entry.record.status;
    entry.record = refreshDroneRecord(entry.record, entry.view, {
      now,
      catalogue: this.catalogue,
      customName: entry.customName,
      evidence: entry.evidence,
      isSimulatedNode: (nodeId) => this.originOf(nodeId, snapshot),
    });
    if (previousStatus === "actif" && entry.record.status === "perdu") {
      this.events.add("warning", `Registre : ${entry.record.droneId} (${entry.record.name}) perdu`, { kind: "drone-lost", droneId: entry.record.droneId });
    }
  }

  private originOf(nodeId: string, snapshot: DroneSnapshot): boolean | null {
    const verdict = snapshot.isSimulatedNode(nodeId);
    if (verdict !== null) this.nodeOrigins.set(nodeId, verdict);
    return this.nodeOrigins.get(nodeId) ?? null;
  }

  private persist(now: number): void {
    const due = [...this.entries.values()].filter(
      (entry) => entry.savedKey !== materialKey(entry.record) || (entry.record.status === "actif" && now - entry.savedAt >= RESAVE_EVERY_MS),
    );
    this.save(due, now);
  }

  private save(entries: DroneEntry[], now: number): void {
    if (entries.length === 0) return;
    this.store.save(entries.map((entry) => ({ record: entry.record, customName: entry.customName, evidence: entry.evidence })));
    for (const entry of entries) {
      entry.savedKey = materialKey(entry.record);
      entry.savedAt = now;
    }
  }

  private trimEntries(): void {
    if (this.entries.size <= MAX_ENTRIES) return;
    const oldest = this.records().filter((record) => record.status === "perdu").slice(MAX_ENTRIES - this.entries.size);
    for (const record of oldest) this.entries.delete(record.droneId);
    this.store.remove(oldest.map((record) => record.droneId));
  }

  private ownerOf(trackId: string): DroneEntry | undefined {
    const droneId = this.owners.get(trackId);
    return droneId ? this.entries.get(droneId) : undefined;
  }

  private findByIdentity(uasId: string | null, mac: string | null, ssid: string | null = null): DroneEntry | undefined {
    const entries = [...this.entries.values()];
    return (
      (uasId ? entries.find((entry) => entry.record.identifiers.uasId === uasId || entry.evidence.uasIds.includes(uasId) || entry.record.announcedId === uasId) : undefined) ??
      (mac ? entries.find((entry) => entry.record.identifiers.mac === mac || entry.evidence.macs.includes(mac) || (entry.record.macs ?? []).includes(mac)) : undefined) ??
      (mac && ssid?.trim() && isLocallyAdministered(mac) ? entries.find((entry) => isRotatingAccessPoint(entry, ssid)) : undefined)
    );
  }
}

function emptyView(): LiveView {
  return { tracks: [], announced: null };
}

function isIdentifiedTrack(track: TrackState): boolean {
  return Boolean(track.mac || track.uasId);
}

function isAnonymous(entry: DroneEntry): boolean {
  const { uasId, mac, ssid } = entry.record.identifiers;
  return !uasId && !mac && !ssid && entry.evidence.uasIds.length === 0 && entry.evidence.macs.length === 0 && entry.view.announced === null;
}

function isRotatingAccessPoint(entry: DroneEntry, ssid: string): boolean {
  const { identifiers } = entry.record;
  const isSameNetwork = identifiers.ssid === ssid || entry.evidence.ssids.includes(ssid);
  const macs = [identifiers.mac, ...entry.evidence.macs, ...(entry.record.macs ?? [])].filter((mac): mac is string => Boolean(mac));
  return isSameNetwork && macs.length > 0 && macs.every((mac) => isLocallyAdministered(mac));
}

function anchorOf(view: LiveView): Anchor | null {
  const measured = bestEstimate(view.tracks.filter(isIdentifiedTrack));
  const announced = view.announced?.drone ?? null;
  if (measured) return { lat: measured.lat, lon: measured.lon, radiusM: measured.cep90M };
  if (announced && !view.announced?.isSuspect) return { lat: announced.lat, lon: announced.lon, radiusM: ANNOUNCED_RADIUS_M };
  return null;
}

function knownSignatures(entry: DroneEntry, catalogue: Catalogue): Signature[] {
  const fromProtocol = identifyProtocol(catalogue, entry.evidence)?.sheet.signature;
  const signatures = entry.evidence.signatures.filter((signature) => signature !== "unknown");
  return fromProtocol && fromProtocol !== "unknown" ? [...new Set([...signatures, fromProtocol])] : signatures;
}

function numberOf(droneId: string): number {
  const value = Number(droneId.replace(/^d-/, ""));
  return Number.isFinite(value) ? value : 0;
}
