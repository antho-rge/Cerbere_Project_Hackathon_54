import { emitterQueryFrom, MAX_EMITTER_LIMIT } from "../../shared/observations.ts";
import { emittersCsv } from "./emitterCsv.ts";
import type { ObservationBook } from "./observationBook.ts";
import { dayOf, fileNameOf } from "./observationJournal.ts";

type Handler = (request: Request) => Response | Promise<Response>;
type Guard = (handler: Handler) => Handler;

export function observationRoutes(book: ObservationBook, guard: Guard) {
  return {
    "/api/observations": {
      GET: guard((request) => Response.json(book.query(emitterQueryFrom(new URL(request.url).searchParams)))),
      DELETE: guard(async () => Response.json(await book.purge())),
    },
    "/api/observations.csv": guard((request) => {
      const params = new URL(request.url).searchParams;
      if (!params.has("limit")) params.set("limit", String(MAX_EMITTER_LIMIT));
      const { emitters } = book.index.query(emitterQueryFrom(params));
      return new Response(emittersCsv(emitters), {
        headers: { "content-type": "text/csv; charset=utf-8", "content-disposition": `attachment; filename="ecoute-${dayOf(Date.now())}.csv"` },
      });
    }),
    "/api/observations/journal": guard(async (request) => {
      const requested = new URL(request.url).searchParams.get("jour") ?? dayOf(Date.now());
      if (!/^\d{4}-\d{2}-\d{2}$/.test(requested)) return Response.json({ error: "jour attendu au format AAAA-MM-JJ" }, { status: 400 });
      await book.journal?.flushed();
      const path = book.journal?.pathOf(requested) ?? null;
      if (!path) return Response.json({ error: `aucun journal d'écoute pour le ${requested}` }, { status: 404 });
      return new Response(Bun.file(path), {
        headers: { "content-type": "application/x-ndjson; charset=utf-8", "content-disposition": `attachment; filename="${fileNameOf(requested)}"` },
      });
    }),
  };
}
