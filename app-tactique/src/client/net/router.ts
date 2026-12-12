import type { ServerMessage, StateMessage } from "../../shared/protocol.ts";
import type { AppStore } from "../state/appState.ts";
import { spectrumKey } from "../state/spectrumBank.ts";
import { isAuthRefusal } from "../state/token.ts";

export type StateFilter = (state: StateMessage) => StateMessage;

export function applyServerMessage(store: AppStore, message: ServerMessage, filter: StateFilter = (state) => state): void {
  switch (message.type) {
    case "state":
      store.set({ server: filter(message), serverReceivedAt: Date.now(), ...(store.get().isAuthRefused ? { isAuthRefused: false } : {}) });
      return;
    case "welcome":
      store.set({ scenarios: message.scenarios ?? [], publicUrl: message.publicUrl ?? null });
      return;
    case "spectrumRelay": {
      const state = store.get();
      store.set({ spectra: { ...state.spectra, [spectrumKey(message)]: message }, lastSpectrum: message, spectrumTick: state.spectrumTick + 1 });
      return;
    }
    case "feed":
      store.set({ feeds: { ...store.get().feeds, [message.nodeId]: message } });
      return;
    case "error":
      store.set({ lastError: message.reason, ...(isAuthRefusal(message.reason) ? { isAuthRefused: true } : {}) });
      return;
    default:
      return;
  }
}
