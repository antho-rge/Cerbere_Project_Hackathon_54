import { existsSync, statSync } from "node:fs";
import { join, normalize, resolve } from "node:path";
import type { Server, ServerWebSocket } from "bun";
import { deniedResponse, isTokenValid, tokenOfRequest } from "./access.ts";
import { catalogueResponse, loadCatalogue } from "./catalogue/loadCatalogue.ts";
import { FileDroneStore } from "./drones/droneStore.ts";
import { ANTENNA_PRESETS } from "../shared/antenna.ts";
import { CAMERAS_FILE, FileCameraStore } from "./cameras/cameraStore.ts";
import { cameraRoutes } from "./cameras/cameraRoutes.ts";
import { CAPTURE_POINTS_FILE, FileCapturePointStore } from "./stations/capturePointStore.ts";
import { Hub, type Client } from "./hub.ts";
import { OBSERVATIONS_FOLDER } from "./observations/observationJournal.ts";
import { observationRoutes } from "./observations/observationRoutes.ts";
import { listSessions } from "./recording.ts";
import { CAPTURES_FOLDER } from "./iqCaptures/captureFiles.ts";
import { captureRoutes } from "./iqCaptures/captureRoutes.ts";
import { JOURNAL_FOLDER } from "./journal/journalBook.ts";
import { journalRoutes } from "./journal/journalRoutes.ts";
import { trackRoutes } from "./tracking/trackRoutes.ts";
import { lanAddress, svgQr, type TlsFiles } from "./network.ts";

export const APP_ROOT = resolve(import.meta.dir, "../..");
const CLIENT_ENTRY = join(APP_ROOT, "src/client/index.html");
const PUBLIC_DIR = join(APP_ROOT, "public");
const DOWNLOADS_DIR = join(APP_ROOT, "telechargements");

type Download = { route: string; fileName: string; contentType: string; missingMessage: string };

const DOWNLOADS: Download[] = [
  {
    route: "/api/agent-drone.apk",
    fileName: "agent-drone.apk",
    contentType: "application/vnd.android.package-archive",
    missingMessage: "application Android pas encore publiée sur ce serveur",
  },
  {
    route: "/api/relais-sdr.zip",
    fileName: "relais-sdr.zip",
    contentType: "application/zip",
    missingMessage: "kit du relais SDR pas encore publié sur ce serveur",
  },
];
export const DEFAULT_CATALOGUE_PATH = resolve(APP_ROOT, "../catalogue-drones/catalogue.json");
export const DRONE_REGISTER_FILE = "registre.jsonl";

export type ServerOptions = {
  port: number;
  hostname?: string;
  tls?: TlsFiles | null;
  sessionsDir?: string;
  seed?: number;
  isDevelopment?: boolean;
  token?: string | null;
  cataloguePath?: string;
};

export type RunningServer = {
  hub: Hub;
  server: Server<SocketData>;
  localUrl: string;
  lanUrl: string | null;
  stop(): Promise<void>;
};

type SocketData = { client: Client | null };

export async function startServer(options: ServerOptions): Promise<RunningServer> {
  const sessionsDir = options.sessionsDir ?? join(APP_ROOT, "sessions");
  const token = options.token ?? null;
  const { catalogue, warning } = loadCatalogue(options.cataloguePath ?? DEFAULT_CATALOGUE_PATH);
  if (warning) console.warn(warning);
  const hub = new Hub({ sessionsDir, seed: options.seed, token, catalogue, droneStore: new FileDroneStore(join(sessionsDir, DRONE_REGISTER_FILE)),
    capturePointStore: new FileCapturePointStore(join(sessionsDir, CAPTURE_POINTS_FILE)),
    cameraStore: new FileCameraStore(join(sessionsDir, CAMERAS_FILE)),
    observationsDir: join(sessionsDir, OBSERVATIONS_FOLDER),
    journalDir: join(sessionsDir, JOURNAL_FOLDER),
    capturesDir: join(sessionsDir, CAPTURES_FOLDER),
  });
  const guard =
    <T extends unknown[]>(handler: (request: Request, ...rest: T) => Response | Promise<Response>) =>
    (request: Request, ...rest: T) =>
      isTokenValid(token, tokenOfRequest(request)) ? handler(request, ...rest) : deniedResponse();
  const scheme = options.tls ? "https" : "http";
  const clientPage = await loadClientPage();
  const server = Bun.serve<SocketData>({
    port: options.port,
    hostname: options.hostname ?? "0.0.0.0",
    development: options.isDevelopment ?? false,
    ...(options.tls ? { tls: { cert: Bun.file(options.tls.cert), key: Bun.file(options.tls.key) } } : {}),
    routes: {
      "/": clientPage ?? waitingPage(),
      "/index.html": clientPage ?? waitingPage(),
      "/api/info": guard(() => Response.json({ ...hub.info(), catalogue: catalogue.source, isTokenRequired: token !== null })),
      "/api/state": guard(() => Response.json(hub.active.state())),
      "/api/sessions": guard(() => Response.json(listSessions(sessionsDir))),
      ...Object.fromEntries(DOWNLOADS.map((download) => [download.route, guard(() => downloadResponse(download))])),
      "/api/drones": guard(() => Response.json(hub.live.drones.records())),
      "/api/stations": guard(() => Response.json(hub.live.stations())),
      "/api/antennes": guard(() => Response.json(ANTENNA_PRESETS)),
      "/api/catalogue": guard(() => Response.json(catalogueResponse(catalogue))),
      ...observationRoutes(hub.live.observations, guard),
      ...journalRoutes(() => hub.live.journal, guard),
      ...cameraRoutes(() => hub.live.cameras, guard, () => hub.broadcastState()),
      ...captureRoutes(() => hub.live.captures, guard),
      ...trackRoutes(() => hub.active.publisher.history, guard),
      "/api/qr.svg": guard(async (request: Request) => {
        const target = new URL(request.url).searchParams.get("url") ?? hub.publicUrl ?? hub.lanUrl ?? request.url;
        return new Response(await svgQr(target), { headers: { "content-type": "image/svg+xml" } });
      }),
      "/api/public-url": {
        POST: async (request: Request, server: Server<SocketData>) => {
          const address = server.requestIP(request)?.address ?? "";
          if (!isLoopback(address)) return new Response("réservé à la machine locale", { status: 403 });
          const body = (await request.json().catch(() => ({}))) as { url?: unknown };
          hub.publicUrl = typeof body.url === "string" && body.url.startsWith("http") ? body.url : null;
          hub.live.events.add("info", hub.publicUrl ? `Adresse publique : ${hub.publicUrl}` : "Adresse publique retirée");
          return Response.json({ publicUrl: hub.publicUrl });
        },
      },
    },
    fetch(request, server) {
      const url = new URL(request.url);
      if (url.pathname === "/ws") {
        if (server.upgrade(request, { data: { client: null } })) return undefined;
        return new Response("WebSocket attendu", { status: 426 });
      }
      if (url.pathname.startsWith("/api/")) return isTokenValid(token, tokenOfRequest(request)) ? new Response("introuvable", { status: 404 }) : deniedResponse();
      return serveStatic(url.pathname);
    },
    websocket: {
      maxPayloadLength: 16 * 1024 * 1024,
      idleTimeout: 120,
      open(socket: ServerWebSocket<SocketData>) {
        socket.data.client = hub.open({ send: (data) => socket.send(data), close: () => socket.close() });
      },
      message(socket: ServerWebSocket<SocketData>, raw) {
        const client = socket.data.client;
        if (client) hub.receiveRaw(client, typeof raw === "string" ? raw : new TextDecoder().decode(raw));
      },
      close(socket: ServerWebSocket<SocketData>) {
        const client = socket.data.client;
        if (client) hub.close(client);
      },
    },
  });
  const port = server.port;
  const address = lanAddress();
  const localUrl = `${scheme}://localhost:${port}`;
  const lanUrl = address ? `${scheme}://${address}:${port}` : null;
  hub.lanUrl = lanUrl;
  hub.start();
  return {
    hub,
    server,
    localUrl,
    lanUrl,
    async stop() {
      hub.stop();
      await server.stop(true);
    },
  };
}

async function loadClientPage(): Promise<Bun.HTMLBundle | null> {
  if (!existsSync(CLIENT_ENTRY)) return null;
  try {
    const module = (await import(CLIENT_ENTRY)) as { default: Bun.HTMLBundle };
    return module.default;
  } catch (error) {
    console.error(`Interface non chargée : ${(error as Error).message}`);
    return null;
  }
}

function waitingPage(): Response {
  const html = `<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Serveur tactique</title>
<style>body{font:16px/1.5 system-ui,sans-serif;background:#eef0e4;color:#1d2a1f;margin:0;padding:24px}code{background:#cfdcb4;padding:2px 4px}</style></head>
<body><h1>Serveur tactique en marche</h1><p>L'interface web n'est pas encore construite (<code>src/client/index.html</code> absent).</p>
<p>WebSocket : <code>/ws</code>. État courant : <a href="/api/state">/api/state</a>. Infos : <a href="/api/info">/api/info</a>.</p></body></html>`;
  return new Response(html, { headers: { "content-type": "text/html; charset=utf-8" } });
}

function serveStatic(pathname: string): Response {
  const relative = normalize(decodeURIComponent(pathname)).replace(/^([/\\])+/, "");
  const path = resolve(PUBLIC_DIR, relative);
  if (!path.startsWith(PUBLIC_DIR) || !existsSync(path) || !statSync(path).isFile()) return new Response("introuvable", { status: 404 });
  const headers: Record<string, string> = {};
  if (path.endsWith(".webmanifest")) headers["content-type"] = "application/manifest+json";
  if (path.endsWith("sw.js")) headers["service-worker-allowed"] = "/";
  return new Response(Bun.file(path), { headers });
}

function downloadResponse(download: Download): Response {
  const path = join(DOWNLOADS_DIR, download.fileName);
  if (!existsSync(path)) return new Response(download.missingMessage, { status: 404 });
  return new Response(Bun.file(path), {
    headers: {
      "content-type": download.contentType,
      "content-disposition": `attachment; filename="${download.fileName}"`,
    },
  });
}

function isLoopback(address: string): boolean {
  return address === "127.0.0.1" || address === "::1" || address === "::ffff:127.0.0.1";
}
