export type LatLon = { lat: number; lon: number };

type Group = { numbers: number[]; hemisphere: string | null };

const NEGATIVE_HEMISPHERES = new Set(["S", "W", "O"]);
const LONGITUDE_HEMISPHERES = new Set(["E", "W", "O"]);
const TOKEN = /-?\d+(?:\.\d+)?|[NSEWO]|[,;]/g;

export function parseCoordinates(text: string): LatLon | null {
  const normalized = normalize(text);
  if (normalized.length === 0) return null;
  const tokens = normalized.match(TOKEN) ?? [];
  const groups = splitGroups(tokens);
  if (!groups) return null;
  const [first, second] = groups;
  const firstValue = valueOf(first);
  const secondValue = valueOf(second);
  if (firstValue === null || secondValue === null) return null;
  const isSwapped = (first.hemisphere !== null && LONGITUDE_HEMISPHERES.has(first.hemisphere)) || (second.hemisphere !== null && !LONGITUDE_HEMISPHERES.has(second.hemisphere));
  const lat = isSwapped ? secondValue : firstValue;
  const lon = isSwapped ? firstValue : secondValue;
  if (Math.abs(lat) > 90 || Math.abs(lon) > 180) return null;
  return { lat, lon };
}

export function formatLatLon(point: LatLon, digits = 6): string {
  return `${point.lat.toFixed(digits)}, ${point.lon.toFixed(digits)}`;
}

function normalize(text: string): string {
  let value = text
    .toUpperCase()
    .replace(/[′’‘`´]/g, "'")
    .replace(/[″“”]/g, '"')
    .replace(/[º˚]/g, "°")
    .replace(/[−–]/g, "-")
    .trim();
  if (!value.includes(".")) value = value.replace(/(\d),(\d)/g, "$1.$2");
  return value;
}

function splitGroups(tokens: string[]): [Group, Group] | null {
  const groups: Group[] = [];
  let current: Group = { numbers: [], hemisphere: null };
  const close = () => {
    if (current.numbers.length > 0) groups.push(current);
    current = { numbers: [], hemisphere: null };
  };
  for (const token of tokens) {
    if (token === "," || token === ";") {
      close();
      continue;
    }
    if (/^[NSEWO]$/.test(token)) {
      if (current.numbers.length > 0 && current.hemisphere !== null) {
        close();
        current.hemisphere = token;
      } else if (current.numbers.length > 0) {
        current.hemisphere = token;
        close();
      } else {
        if (current.hemisphere !== null) return null;
        current.hemisphere = token;
      }
      continue;
    }
    current.numbers.push(Number(token));
  }
  close();
  if (groups.length === 1) return halve(groups[0]!);
  if (groups.length !== 2) return null;
  return [groups[0]!, groups[1]!];
}

function halve(group: Group): [Group, Group] | null {
  const count = group.numbers.length;
  if (group.hemisphere !== null || ![2, 4, 6].includes(count)) return null;
  return [
    { numbers: group.numbers.slice(0, count / 2), hemisphere: null },
    { numbers: group.numbers.slice(count / 2), hemisphere: null },
  ];
}

function valueOf(group: Group): number | null {
  const [degrees, minutes = 0, seconds = 0] = group.numbers;
  if (degrees === undefined || group.numbers.length > 3) return null;
  if (minutes < 0 || minutes >= 60 || seconds < 0 || seconds >= 60) return null;
  if (group.numbers.length > 1 && !Number.isInteger(degrees)) return null;
  if (group.numbers.length > 2 && !Number.isInteger(minutes)) return null;
  const magnitude = Math.abs(degrees) + minutes / 60 + seconds / 3600;
  const isNegative = degrees < 0 || Object.is(degrees, -0) || (group.hemisphere !== null && NEGATIVE_HEMISPHERES.has(group.hemisphere));
  return isNegative ? -magnitude : magnitude;
}
