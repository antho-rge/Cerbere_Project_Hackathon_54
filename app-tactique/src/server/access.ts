import { timingSafeEqual } from "node:crypto";

export const TOKEN_HEADER = "x-jeton";
export const TOKEN_QUERY = "jeton";

export function isTokenRequired(expected: string | null): expected is string {
  return typeof expected === "string" && expected.length > 0;
}

export function isTokenValid(expected: string | null, given: unknown): boolean {
  if (!isTokenRequired(expected)) return true;
  if (typeof given !== "string") return false;
  const expectedBytes = Buffer.from(expected);
  const givenBytes = Buffer.from(given);
  return expectedBytes.length === givenBytes.length && timingSafeEqual(expectedBytes, givenBytes);
}

export function tokenOfRequest(request: Request): string | null {
  const header = request.headers.get(TOKEN_HEADER);
  if (header) return header;
  const authorization = request.headers.get("authorization");
  if (authorization?.startsWith("Bearer ")) return authorization.slice("Bearer ".length);
  return new URL(request.url).searchParams.get(TOKEN_QUERY);
}

export function deniedResponse(): Response {
  return Response.json({ error: "jeton requis (en-tête x-jeton ou paramètre ?jeton=)" }, { status: 401 });
}
