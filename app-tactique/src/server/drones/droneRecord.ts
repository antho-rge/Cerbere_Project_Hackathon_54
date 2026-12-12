import { bandOfFrequency } from "../../shared/bands.ts";
import type { AnnouncedDrone, DetectionSource, DroneRecord, TrackState } from "../../shared/protocol.ts";
import type { Catalogue } from "../catalogue/catalogue.ts";
import { identifyProtocol, type ProtocolEvidence, type ProtocolMatch } from "../catalogue/identifyProtocol.ts";
import { mergeIdentity, type DroneIdentity } from "../../shared/droneIdentity.ts";
import { droneBases, isLocallyAdministered } from "./droneBases.ts";
import { addValue } from "./droneEvidence.ts";

const MAX_SEEN_BY = 16;
const MAX_TRACK_IDS = 20;
const MAX_MACS = 20;
const BASE_CONFIDENCE = 0.2;
const CONFIDENCE_PER_SOURCE = 0.15;
const CONFIDENCE_CLEAR_PROTOCOL = 0.2;
const CONFIDENCE_AMBIGUOUS_PROTOCOL = 0.1;
const CONFIDENCE_ANNOUNCED = 0.1;
const MAX_CONFIDENCE = 0.95;
const NAME_TAIL_LENGTH = 4;
const MAX_NAME_LENGTH = 60;

export type LiveView = { tracks: TrackState[]; announced: AnnouncedDrone | null };

export type RefreshContext = {
  now: number;
  catalogue: Catalogue;
  customName: string | null;
  evidence: ProtocolEvidence;
  isSimulatedNode(nodeId: string): boolean | null;
};

export function newDroneRecord(droneId: string, now: number): DroneRecord {
  return {
    droneId,
    firstSeenT: now,
    lastSeenT: now,
    status: "actif",
    name: "Émetteur",
    protocolId: null,
    confidence: BASE_CONFIDENCE,
    identifiers: { uasId: null, mac: null, ssid: null },
    sources: [],
    seenBy: [],
    trackIds: [],
    announcedId: null,
    position: null,
    pilot: null,
    isSuspect: false,
    weaknessCount: 0,
    bandHz: null,
    isSimulated: false,
    verdict: null,
    vendor: null,
    model: null,
    macs: [],
  };
}

export function hasLiveEvidence(view: LiveView): boolean {
  return view.announced !== null || view.tracks.some((track) => track.status !== "lost");
}

export function refreshDroneRecord(record: DroneRecord, view: LiveView, context: RefreshContext): DroneRecord {
  const isLive = hasLiveEvidence(view);
  const announced = view.announced;
  const sources = [...record.sources];
  for (const track of view.tracks) addValue<DetectionSource>(sources, track.source ?? "sdr");
  if (announced) addValue<DetectionSource>(sources, "remoteid");
  const seenBy = [...record.seenBy];
  for (const nodeId of liveNodes(view)) addValue(seenBy, nodeId);
  const trackIds = [...record.trackIds];
  for (const track of view.tracks) addValue(trackIds, track.trackId);
  const liveMacs = liveMacsOf(view);
  const macs = [...(record.macs ?? [])];
  for (const mac of [...context.evidence.macs, ...liveMacs]) addValue(macs, mac);
  const identifiers = {
    uasId: record.identifiers.uasId ?? context.evidence.uasIds[0] ?? null,
    mac: currentMac(record.identifiers.mac ?? context.evidence.macs[0] ?? null, liveMacs.at(-1) ?? null),
    ssid: record.identifiers.ssid ?? context.evidence.ssids[0] ?? null,
  };
  const identity = mergeIdentity(liveIdentity(view), mergeIdentity({ vendor: record.vendor ?? null, model: record.model ?? null }, droneBases.identify(identifiers)));
  const match = isLive ? identifyProtocol(context.catalogue, context.evidence) : undefined;
  const lastSeenT = isLive ? Math.max(record.lastSeenT, announced ? context.now - announced.lastSeenMs : context.now) : record.lastSeenT;
  return {
    ...record,
    lastSeenT,
    status: isLive ? "actif" : "perdu",
    ...(match === undefined ? { name: context.customName ?? record.name } : protocolFields(match, context, identifiers, sources.length, announced !== null)),
    identifiers,
    sources,
    seenBy: seenBy.slice(-MAX_SEEN_BY),
    trackIds: trackIds.slice(-MAX_TRACK_IDS),
    announcedId: announced?.uasId ?? record.announcedId,
    position: positionOf(view) ?? record.position,
    pilot: announced?.pilot ? { lat: announced.pilot.lat, lon: announced.pilot.lon } : record.pilot,
    isSuspect: announced ? announced.isSuspect : record.isSuspect,
    verdict: announced ? (announced.verdict ?? null) : (record.verdict ?? null),
    bandHz: bandFrequency(view.tracks) ?? record.bandHz ?? null,
    isSimulated: simulatedOf(record, seenBy, context),
    vendor: identity?.vendor ?? null,
    model: identity?.model ?? null,
    macs: macs.slice(-MAX_MACS),
  };
}

function simulatedOf(record: DroneRecord, seenBy: string[], context: RefreshContext): boolean {
  const verdicts = seenBy.map((nodeId) => context.isSimulatedNode(nodeId));
  const known = verdicts.filter((verdict): verdict is boolean => verdict !== null);
  if (known.length === 0) return record.isSimulated ?? false;
  if (known.includes(false)) return false;
  return known.length === verdicts.length || record.isSimulated === true || record.seenBy.length === 0;
}

function liveMacsOf(view: LiveView): string[] {
  const fromTracks = view.tracks.filter((track) => track.status !== "lost").map((track) => track.mac);
  return [...fromTracks, view.announced?.mac].filter((mac): mac is string => typeof mac === "string" && mac.length > 0);
}

function currentMac(known: string | null, latest: string | null): string | null {
  if (!known) return latest;
  return latest && isLocallyAdministered(known) && isLocallyAdministered(latest) ? latest : known;
}

function liveIdentity(view: LiveView): DroneIdentity | null {
  const fromTracks = view.tracks.find((track) => track.vendor || track.model);
  const fromAnnounced = view.announced ? { vendor: view.announced.vendor ?? null, model: view.announced.model ?? null } : null;
  return mergeIdentity(fromAnnounced, fromTracks ? { vendor: fromTracks.vendor ?? null, model: fromTracks.model ?? null } : null);
}

function protocolFields(
  match: ProtocolMatch | null,
  context: RefreshContext,
  identifiers: DroneRecord["identifiers"],
  sourceCount: number,
  isAnnounced: boolean,
): Pick<DroneRecord, "name" | "protocolId" | "weaknessCount" | "confidence"> {
  const protocolShare = match ? (match.isAmbiguous ? CONFIDENCE_AMBIGUOUS_PROTOCOL : CONFIDENCE_CLEAR_PROTOCOL) : 0;
  return {
    name: context.customName ?? displayName(context.evidence, identifiers, match?.sheet.name ?? null, match?.isAmbiguous ? match.sheet.maker : null),
    protocolId: match?.sheet.id ?? context.catalogue.unknownId,
    weaknessCount: match?.sheet.weaknessCount ?? 0,
    confidence: confidenceOf(sourceCount, protocolShare, isAnnounced),
  };
}

export function materialKey(record: DroneRecord): string {
  const { status, name, protocolId, identifiers, sources, trackIds, isSuspect, verdict, announcedId, vendor, model, macs, isSimulated } = record;
  return JSON.stringify({ status, name, protocolId, identifiers, sources, trackIds, isSuspect, verdict, announcedId, vendor, model, macs, isSimulated });
}

export function cleanCustomName(name: string): string | null {
  const trimmed = name.trim().slice(0, MAX_NAME_LENGTH);
  return trimmed.length > 0 ? trimmed : null;
}

function displayName(
  evidence: ProtocolEvidence,
  identifiers: DroneRecord["identifiers"],
  sheetName: string | null,
  ambiguousMaker: string | null,
): string {
  const base = evidence.labels[0] ?? ambiguousMaker ?? sheetName ?? identifiers.ssid ?? "Émetteur";
  const tail = tailOf(identifiers.uasId ?? identifiers.mac);
  return tail && !base.includes(tail) ? `${base} ${tail}` : base;
}

function tailOf(identifier: string | null): string | null {
  if (!identifier) return null;
  const compact = identifier.replace(/[^0-9A-Za-z]/g, "");
  return compact.length > NAME_TAIL_LENGTH ? compact.slice(-NAME_TAIL_LENGTH) : compact || null;
}

function confidenceOf(sourceCount: number, protocolShare: number, isAnnounced: boolean): number {
  const value = BASE_CONFIDENCE + CONFIDENCE_PER_SOURCE * sourceCount + protocolShare + (isAnnounced ? CONFIDENCE_ANNOUNCED : 0);
  return Math.round(Math.min(MAX_CONFIDENCE, value) * 100) / 100;
}

function liveNodes(view: LiveView): string[] {
  const fromTracks = view.tracks.flatMap((track) => (track.status === "lost" ? [] : (track.detectedBy ?? track.confirmedBy)));
  const fromAnnounced = view.announced?.seenBy.map((sighting) => sighting.nodeId) ?? [];
  return [...fromTracks, ...fromAnnounced];
}

function positionOf(view: LiveView): DroneRecord["position"] {
  const measured = bestEstimate(view.tracks);
  const announced = view.announced?.drone ?? null;
  const measuredPosition = measured ? { lat: measured.lat, lon: measured.lon, kind: "mesurée" as const, cepM: measured.cep50M } : null;
  if (view.announced?.isSuspect && measuredPosition) return measuredPosition;
  if (announced) return { lat: announced.lat, lon: announced.lon, kind: "annoncée", cepM: null };
  return measuredPosition;
}

export function bestEstimate(tracks: TrackState[]): NonNullable<TrackState["estimate"]> | null {
  const located = tracks.filter((track) => track.status !== "lost" && track.estimate).map((track) => track.estimate!);
  return located.reduce<NonNullable<TrackState["estimate"]> | null>((best, estimate) => (!best || estimate.cep50M < best.cep50M ? estimate : best), null);
}

function bandFrequency(tracks: TrackState[]): number | null {
  const linkTrack = tracks.find((track) => !track.mac && !track.uasId) ?? tracks[0];
  if (!linkTrack || !bandOfFrequency(linkTrack.freqHz)) return null;
  return linkTrack.freqHz;
}
