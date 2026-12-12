import { existsSync } from "node:fs";
import { CAPTURE_ID_PATTERN } from "../../shared/signalAnalysis.ts";
import type { CaptureBook } from "./captureBook.ts";

type Handler = (request: Request) => Response | Promise<Response>;
type Guard = (handler: Handler) => Handler;

export function captureRoutes(captures: () => CaptureBook, guard: Guard) {
  const file = (kind: "data" | "meta") =>
    guard((request) => {
      const captureId = captureIdOf(request, kind);
      if (!captureId) return Response.json({ error: "identifiant d'extrait invalide" }, { status: 400 });
      const path = kind === "data" ? captures().dataPath(captureId) : captures().metaPath(captureId);
      if (!path || !existsSync(path)) return Response.json({ error: `extrait ${captureId} introuvable` }, { status: 404 });
      const suffix = kind === "data" ? "sigmf-data" : "sigmf-meta";
      return new Response(Bun.file(path), {
        headers: {
          "content-type": kind === "data" ? "application/octet-stream" : "application/json; charset=utf-8",
          "content-disposition": `attachment; filename="${captureId}.${suffix}"`,
        },
      });
    });
  return {
    "/api/captures": guard((request) => {
      const trackId = new URL(request.url).searchParams.get("trackId");
      return Response.json({ captures: captures().list(trackId || null) });
    }),
    "/api/captures/:captureId": {
      DELETE: guard((request) => {
        const captureId = captureIdOf(request, null);
        if (!captureId) return Response.json({ error: "identifiant d'extrait invalide" }, { status: 400 });
        if (!captures().remove(captureId)) return Response.json({ error: `extrait ${captureId} introuvable` }, { status: 404 });
        return Response.json({ deleted: captureId });
      }),
    },
    "/api/captures/:captureId/data": file("data"),
    "/api/captures/:captureId/meta": file("meta"),
  };
}

function captureIdOf(request: Request, suffix: "data" | "meta" | null): string | null {
  const parts = new URL(request.url).pathname.split("/").filter(Boolean);
  const index = suffix ? parts.length - 2 : parts.length - 1;
  const raw = parts[index];
  if (!raw) return null;
  const captureId = decodeURIComponent(raw);
  return CAPTURE_ID_PATTERN.test(captureId) ? captureId : null;
}
