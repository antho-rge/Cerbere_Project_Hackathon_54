import type { CaptureRef, IqFormat } from "../../shared/protocol.ts";

export const SIGMF_EXTENSION_KEY = "app-tactique:capture";

const DATATYPES: Record<IqFormat, string> = { cu8: "cu8", cs8: "ci8", cs16: "ci16_le" };

export function sigmfMeta(ref: CaptureRef, note: string | null): Record<string, unknown> {
  const analysis = ref.analysis;
  return {
    global: {
      "core:datatype": DATATYPES[ref.format],
      "core:sample_rate": ref.rateHz,
      "core:version": "1.0.0",
      "core:recorder": ref.nodeId,
      ...(note ? { "core:description": note } : {}),
      [SIGMF_EXTENSION_KEY]: ref,
    },
    captures: [{ "core:sample_start": 0, "core:frequency": ref.centerHz, "core:datetime": new Date(ref.t).toISOString() }],
    annotations: analysis
      ? [
          {
            "core:sample_start": 0,
            "core:label": analysis.label,
            "core:comment": (analysis.evidence ?? []).join(" ; ") || analysis.family,
            ...(ref.freqHz !== null && analysis.occupiedBwHz
              ? { "core:freq_lower_edge": ref.freqHz - analysis.occupiedBwHz / 2, "core:freq_upper_edge": ref.freqHz + analysis.occupiedBwHz / 2 }
              : {}),
          },
        ]
      : [],
  };
}

export function refFromMeta(meta: unknown): CaptureRef | null {
  if (typeof meta !== "object" || meta === null) return null;
  const global = (meta as { global?: Record<string, unknown> }).global;
  const ref = global?.[SIGMF_EXTENSION_KEY] as Partial<CaptureRef> | undefined;
  if (!ref || typeof ref.captureId !== "string" || typeof ref.t !== "number" || typeof ref.bytes !== "number") return null;
  return ref as CaptureRef;
}
