import { expect, test } from "bun:test";
import { parseCoordinates } from "../../src/client/state/coordinates.ts";

const S20 = { lat: 48.811149, lon: 7.837998 };
const DMS = { lat: 48 + 48 / 60 + 40.55 / 3600, lon: 7 + 50 / 60 + 15.63 / 3600 };

function expectNear(text: string, expected: { lat: number; lon: number }) {
  const parsed = parseCoordinates(text);
  expect(parsed).not.toBeNull();
  expect(parsed!.lat).toBeCloseTo(expected.lat, 7);
  expect(parsed!.lon).toBeCloseTo(expected.lon, 7);
}

test("degrés décimaux, avec virgule, point-virgule ou espace", () => {
  expectNear("48.811149, 7.837998", S20);
  expectNear("48.811149,7.837998", S20);
  expectNear("  48.811149 7.837998 ", S20);
  expectNear("48,811149; 7,837998", S20);
  expectNear("48,811149, 7,837998", S20);
  expectNear("-33.86, -151.2", { lat: -33.86, lon: -151.2 });
});

test("degrés-minutes-secondes, avec ou sans symboles et hémisphères", () => {
  expectNear("48 48 40.55, 7 50 15.63", DMS);
  expectNear("48 48 40.55 7 50 15.63", DMS);
  expectNear(`48°48'40.55"N 7°50'15.63"E`, DMS);
  expectNear("48°48′40.55″N, 7°50′15.63″E", DMS);
  expectNear(`N 48°48'40.55" E 7°50'15.63"`, DMS);
  expectNear(`7°50'15.63"E 48°48'40.55"N`, DMS);
  expectNear(`48°48'40,55"N 7°50'15,63"E`, DMS);
  expectNear(`48°48'40.55"S 7°50'15.63"O`, { lat: -DMS.lat, lon: -DMS.lon });
});

test("degrés et minutes décimales", () => {
  expectNear("48 48.676, 7 50.26", { lat: 48 + 48.676 / 60, lon: 7 + 50.26 / 60 });
});

test("refus : texte vide, illisible, hors limites, minutes de 60", () => {
  for (const text of ["", "bonjour", "48.81", "91, 7", "48, 181", "48 60 10, 7 50 15", "1 2 3 4 5", "48.5 30, 7 10"]) {
    expect(parseCoordinates(text)).toBeNull();
  }
});
