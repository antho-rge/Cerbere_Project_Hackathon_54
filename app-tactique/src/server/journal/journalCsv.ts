import type { JournalEntry } from "../../shared/protocol.ts";

const BOM = "﻿";
const SEPARATOR = ";";
const FORMULA_START = /^[=+\-@\t\r]/;

type Column = { title: string; value: (entry: JournalEntry) => string | null };

const COLUMNS: readonly Column[] = [
  { title: "horodatage", value: (entry) => stamp(entry.t) },
  { title: "t_ms", value: (entry) => String(entry.t) },
  { title: "niveau", value: (entry) => entry.level },
  { title: "type", value: (entry) => entry.kind },
  { title: "piste", value: (entry) => entry.trackId },
  { title: "poste", value: (entry) => entry.nodeId },
  { title: "drone", value: (entry) => entry.droneId },
  { title: "texte", value: (entry) => entry.text },
];

export function journalCsv(entries: readonly JournalEntry[]): string {
  const lines = [COLUMNS.map((column) => column.title).join(SEPARATOR)];
  for (const entry of entries) lines.push(COLUMNS.map((column) => cell(column.value(entry))).join(SEPARATOR));
  return `${BOM}${lines.join("\r\n")}\r\n`;
}

function cell(value: string | null): string {
  if (value === null || value === "") return "";
  const safe = FORMULA_START.test(value) ? `'${value}` : value;
  return /[";\r\n]/.test(safe) ? `"${safe.replaceAll('"', '""')}"` : safe;
}

function stamp(t: number): string {
  const date = new Date(t);
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}
