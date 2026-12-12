import type { CameraDesk } from "./cameraDesk.ts";

type Handler = (request: Request) => Response | Promise<Response>;
type Guard = (handler: Handler) => Handler;

export function cameraRoutes(desk: () => CameraDesk, guard: Guard, onChange: () => void) {
  return {
    "/api/cameras": {
      GET: guard(() => Response.json({ cameras: desk().all() })),
      PUT: guard(async (request) => {
        const body = (await request.json().catch(() => null)) as { cameras?: unknown } | null;
        if (typeof body !== "object" || body === null) return Response.json({ error: "corps JSON attendu" }, { status: 400 });
        const result = desk().replaceAll(body.cameras);
        if (!result.ok) return Response.json({ error: result.reason }, { status: 400 });
        onChange();
        return Response.json({ cameras: result.cameras });
      }),
    },
  };
}
