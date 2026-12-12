import type { CameraInput } from "../../shared/protocol.ts";
import type { Connection } from "../net/connection.ts";
import type { AppStore } from "./appState.ts";
import { cameraInputFrom, isPreviewSettled, serverCameras, type CameraPatch } from "./cameras.ts";

export type CameraControl = {
  select(cameraId: string | null): void;
  hold(cameraId: string, patch: CameraPatch): void;
  commit(cameraId: string, patch: CameraPatch): void;
  create(input: CameraInput): void;
  remove(cameraId: string): void;
};

export function cameraControl(store: AppStore, connection: Connection): CameraControl {
  let awaitedName: string | null = null;
  let knownIds = new Set<string>();

  store.subscribe((state, previous) => {
    if (state.server === previous.server) return;
    const cameras = serverCameras(state);
    const preview = state.cameraPreview;
    if (preview && isPreviewSettled(preview, cameras.find((camera) => camera.cameraId === preview.cameraId), Date.now())) store.set({ cameraPreview: null });
    if (awaitedName !== null) {
      const created = cameras.find((camera) => camera.name === awaitedName && !knownIds.has(camera.cameraId));
      if (created) {
        awaitedName = null;
        store.set({ selectedCameraId: created.cameraId, selectedTrackId: null, selectedDroneId: null });
      }
    }
    if (state.selectedCameraId && !cameras.some((camera) => camera.cameraId === state.selectedCameraId)) store.set({ selectedCameraId: null });
  });

  const merged = (cameraId: string, patch: CameraPatch): CameraPatch => {
    const preview = store.get().cameraPreview;
    return preview && preview.cameraId === cameraId ? { ...preview.patch, ...patch } : patch;
  };

  return {
    select(cameraId) {
      if (store.get().selectedCameraId === cameraId) return;
      store.set({ selectedCameraId: cameraId, cameraPreview: null, ...(cameraId ? { selectedTrackId: null, selectedDroneId: null } : {}) });
    },
    hold(cameraId, patch) {
      store.set({ cameraPreview: { cameraId, patch: merged(cameraId, patch), isHeld: true, sentAt: null } });
    },
    commit(cameraId, patch) {
      const camera = serverCameras(store.get()).find((item) => item.cameraId === cameraId);
      if (!camera) return;
      const full = merged(cameraId, patch);
      store.set({ cameraPreview: { cameraId, patch: full, isHeld: false, sentAt: Date.now() } });
      connection.control({ action: "setCamera", camera: cameraInputFrom(camera, full) });
    },
    create(input) {
      awaitedName = input.name;
      knownIds = new Set(serverCameras(store.get()).map((camera) => camera.cameraId));
      connection.control({ action: "setCamera", camera: input });
    },
    remove(cameraId) {
      store.set({ selectedCameraId: null, cameraPreview: null });
      connection.control({ action: "removeCamera", cameraId });
    },
  };
}
