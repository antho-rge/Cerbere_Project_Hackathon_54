import { dayOf } from "../observations/observationJournal.ts";
import type { JournalBook } from "./journalBook.ts";
import { journalCsv } from "./journalCsv.ts";
import { MAX_JOURNAL_LIMIT, journalQueryFrom } from "./journalQuery.ts";

type Handler = (request: Request) => Response | Promise<Response>;
type Guard = (handler: Handler) => Handler;

export function journalRoutes(journal: () => JournalBook, guard: Guard) {
  return {
    "/api/journal": guard((request) => Response.json(journal().query(journalQueryFrom(new URL(request.url).searchParams)))),
    "/api/journal.csv": guard((request) => {
      const params = new URL(request.url).searchParams;
      if (!params.has("limit")) params.set("limit", String(MAX_JOURNAL_LIMIT));
      const { entries } = journal().query(journalQueryFrom(params));
      return new Response(journalCsv(entries), {
        headers: { "content-type": "text/csv; charset=utf-8", "content-disposition": `attachment; filename="journal-${dayOf(Date.now())}.csv"` },
      });
    }),
  };
}
