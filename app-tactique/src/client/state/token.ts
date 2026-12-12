const TOKEN_KEY = "app-tactique.jeton";
const TOKEN_PARAM = "jeton";

let currentToken: string | null = null;

export function resolveToken(params: URLSearchParams, stored: string | null): string | null {
  const fromUrl = params.get(TOKEN_PARAM)?.trim();
  if (fromUrl) return fromUrl;
  return stored && stored.trim() ? stored.trim() : null;
}

export function loadToken(params: URLSearchParams): string | null {
  const stored = readStored();
  currentToken = resolveToken(params, stored);
  if (currentToken && currentToken !== stored) writeStored(currentToken);
  return currentToken;
}

export function token(): string | null {
  return currentToken;
}

export function withToken(url: string, value: string | null = currentToken): string {
  if (!value) return url;
  const isAbsolute = /^[a-z]+:\/\//i.test(url);
  const parsed = new URL(url, isAbsolute ? undefined : "http://local");
  parsed.searchParams.set(TOKEN_PARAM, value);
  return isAbsolute ? parsed.toString() : `${parsed.pathname}${parsed.search}${parsed.hash}`;
}

export function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  if (currentToken) headers.set("x-jeton", currentToken);
  return fetch(withToken(path), { ...init, headers });
}

export function isAuthRefusal(reason: string): boolean {
  return /jeton|token|non autoris|unauthori|forbidden/i.test(reason);
}

export const AUTH_REFUSED_TEXT = "Le serveur refuse cet appareil : jeton absent ou faux. Ouvre le lien complet donné au lancement du serveur (il se termine par ?jeton=...).";

function readStored(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

function writeStored(value: string): void {
  try {
    localStorage.setItem(TOKEN_KEY, value);
  } catch {
    return;
  }
}
