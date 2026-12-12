import type { ServerMessage } from "../shared/protocol.ts";

export type LinkOrigin = "socket" | "sim" | "replay";

export type Link = {
  linkId: string;
  origin: LinkOrigin;
  send(message: ServerMessage): void;
};

let linkCounter = 0;

export function nextLinkId(prefix: string): string {
  linkCounter += 1;
  return `${prefix}-${linkCounter}`;
}
