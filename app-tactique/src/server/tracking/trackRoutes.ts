import type { TrackHistoryBook } from "./trackHistory.ts";

type Handler = (request: Request) => Response | Promise<Response>;
type Guard = (handler: Handler) => Handler;

const TRACK_ID_PATTERN = /^[A-Za-z0-9._-]{1,40}$/;

export function trackRoutes(history: () => TrackHistoryBook, guard: Guard) {
  return {
    "/api/tracks/:trackId/history": guard((request) => {
      const parts = new URL(request.url).pathname.split("/").filter(Boolean);
      const trackId = decodeURIComponent(parts.at(-2) ?? "");
      if (!TRACK_ID_PATTERN.test(trackId)) return Response.json({ error: "identifiant de piste invalide" }, { status: 400 });
      const samples = history().samples(trackId);
      if (!samples) return Response.json({ error: `aucun historique pour la piste ${trackId}` }, { status: 404 });
      return Response.json({ samples });
    }),
  };
}
