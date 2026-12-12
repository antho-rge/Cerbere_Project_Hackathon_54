import { wifiChannel, type HeardEmitter } from "../../shared/observations.ts";

const BOM = "﻿";
const SEPARATOR = ";";
const FORMULA_START = /^[=+\-@\t\r]/;

type Column = { title: string; value: (emitter: HeardEmitter) => string | number | null; isText?: boolean };

const COLUMNS: readonly Column[] = [
  { title: "type", value: (emitter) => emitter.kind },
  { title: "adresse", value: (emitter) => emitter.mac, isText: true },
  { title: "adresse_aleatoire", value: (emitter) => yesNo(emitter.isRandomMac) },
  { title: "nom", value: (emitter) => emitter.name, isText: true },
  { title: "constructeur", value: (emitter) => emitter.vendor, isText: true },
  { title: "modele", value: (emitter) => emitter.model, isText: true },
  { title: "drone", value: (emitter) => yesNo(emitter.isDrone) },
  { title: "raison_drone", value: (emitter) => emitter.droneReason },
  { title: "frequence_mhz", value: (emitter) => (emitter.freqHz === null ? null : Math.round(emitter.freqHz / 1e6)) },
  { title: "canal", value: (emitter) => wifiChannel(emitter.freqHz) },
  { title: "largeur_mhz", value: (emitter) => (emitter.bwHz === null ? null : Math.round(emitter.bwHz / 1e6)) },
  { title: "securite", value: (emitter) => emitter.security, isText: true },
  { title: "niveau_max_db", value: (emitter) => emitter.bestRssiDb },
  { title: "dernier_niveau_db", value: (emitter) => emitter.lastRssiDb },
  { title: "ecoutes", value: (emitter) => emitter.count },
  { title: "annonces_ble", value: (emitter) => (emitter.kind === "ble" ? emitter.advertCount : null) },
  { title: "premiere", value: (emitter) => stamp(emitter.firstSeenT) },
  { title: "derniere", value: (emitter) => stamp(emitter.lastSeenT) },
  { title: "lat_niveau_max", value: (emitter) => emitter.bestAt?.lat ?? null },
  { title: "lon_niveau_max", value: (emitter) => emitter.bestAt?.lon ?? null },
  { title: "precision_m", value: (emitter) => (emitter.bestAt?.accM == null ? null : Math.round(emitter.bestAt.accM)) },
  { title: "agents", value: (emitter) => emitter.heardBy.map((item) => item.name).join(", "), isText: true },
  { title: "services_ble", value: (emitter) => emitter.serviceUuids.join(" "), isText: true },
  { title: "societes_ble", value: (emitter) => emitter.manufacturerIds.join(" ") },
];

export function emittersCsv(emitters: readonly HeardEmitter[]): string {
  const lines = [COLUMNS.map((column) => column.title).join(SEPARATOR)];
  for (const emitter of emitters) lines.push(COLUMNS.map((column) => cell(column.value(emitter), column.isText === true)).join(SEPARATOR));
  return `${BOM}${lines.join("\r\n")}\r\n`;
}

function cell(value: string | number | null, isText: boolean): string {
  if (value === null || value === "") return "";
  const text = typeof value === "number" ? String(value).replace(".", ",") : value;
  const safe = isText && FORMULA_START.test(text) ? `'${text}` : text;
  return /[";\r\n]/.test(safe) ? `"${safe.replaceAll('"', '""')}"` : safe;
}

function yesNo(value: boolean): string {
  return value ? "oui" : "non";
}

function stamp(t: number): string {
  const date = new Date(t);
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}
