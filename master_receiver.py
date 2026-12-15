import argparse
import json
import os
import socket
import threading
import time
from collections import deque
import cv2
import numpy as np

from config import CAMERAS
from step4_triangulate import get_ray, triangulate_rays


class Kalman3D:
    """Filtre de Kalman 3D (position + vitesse) pour lisser et gérer les trous."""
    def __init__(self):
        self.kf = cv2.KalmanFilter(6, 3)
        self.kf.measurementMatrix = np.hstack([np.eye(3), np.zeros((3, 3))]).astype(np.float32)
        self.kf.processNoiseCov = np.eye(6, dtype=np.float32) * 0.5
        self.kf.measurementNoiseCov = np.eye(3, dtype=np.float32) * 1.5
        self.initialized = False
        self.last_t = None

    def update(self, pos_3d: np.ndarray, t: float) -> np.ndarray:
        if not self.initialized:
            self.kf.statePost = np.array([pos_3d[0], pos_3d[1], pos_3d[2], 0, 0, 0], dtype=np.float32)
            self.initialized = True
            self.last_t = t
            return pos_3d

        dt = max(1e-3, min(1.0, t - self.last_t))
        self.last_t = t
        self.kf.transitionMatrix = np.array([
            [1, 0, 0, dt, 0,  0],
            [0, 1, 0, 0,  dt, 0],
            [0, 0, 1, 0,  0,  dt],
            [0, 0, 0, 1,  0,  0],
            [0, 0, 0, 0,  1,  0],
            [0, 0, 0, 0,  0,  1],
        ], dtype=np.float32)

        self.kf.predict()
        est = self.kf.correct(np.array(pos_3d, dtype=np.float32).reshape(3, 1))
        return est[:3].flatten()


def draw_radar(history, cams_pos, scale=4.0, size=600):
    """Dashboard radar 2D (Est / Nord) + altitude."""
    img = np.zeros((size, size, 3), dtype=np.uint8)
    cx, cy = size // 2, size // 2

    # Grille concentrique (tous les 25 m)
    for r_m in [25, 50, 75, 100]:
        cv2.circle(img, (cx, cy), int(r_m * scale), (40, 40, 40), 1)
    cv2.line(img, (cx, 0), (cx, size), (40, 40, 40), 1)
    cv2.line(img, (0, cy), (size, cy), (40, 40, 40), 1)

    # Positions des caméras
    for name, pos in cams_pos.items():
        px = int(cx + pos[0] * scale)
        py = int(cy - pos[1] * scale)
        cv2.drawMarker(img, (px, py), (255, 200, 0), cv2.MARKER_TRIANGLE_UP, 12, 2)
        cv2.putText(img, name, (px + 8, py), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 200, 0), 1)

    # Trajectoire 3D
    pts = []
    for p in history:
        px = int(cx + p["x"] * scale)
        py = int(cy - p["y"] * scale)
        pts.append((px, py))
    for i in range(1, len(pts)):
        cv2.line(img, pts[i - 1], pts[i], (0, 255, 100), 2)

    if history:
        last = history[-1]
        cv2.circle(img, pts[-1], 6, (0, 0, 255), -1)
        info = f"X:{last['x']:.1f}m  Y:{last['y']:.1f}m  ALT:{last['z']:.1f}m  ({last['n_cams']} cams)"
        cv2.putText(img, info, (15, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 255, 255), 2)
    else:
        cv2.putText(img, "CERBERE LIVE - En attente de detections...", (15, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (200, 200, 200), 1)

    return img


def main():
    parser = argparse.ArgumentParser(description="CERBÈRE - Nœud Maître (Triangulation 3D)")
    parser.add_argument("--port", type=int, default=5005, help="Port UDP d'écoute")
    parser.add_argument("--calib", default="outputs/calibration.json", help="Fichier de calibration")
    parser.add_argument("--max-age", type=float, default=0.35, help="Fenêtre temporelle max (s)")
    args = parser.parse_args()

    with open(args.calib, "r", encoding="utf-8") as f:
        calib = json.load(f)

    latest_obs = {}
    obs_lock = threading.Lock()
    stop_event = threading.Event()

    def udp_listener():
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("0.0.0.0", args.port))
        sock.settimeout(0.2)
        while not stop_event.is_set():
            try:
                data, _ = sock.recvfrom(4096)
                msg = json.loads(data.decode("utf-8"))
                with obs_lock:
                    latest_obs[msg["cam"]] = msg
            except socket.timeout:
                continue
            except Exception as e:
                print(f"[UDP] Erreur: {e}")

    threading.Thread(target=udp_listener, daemon=True).start()
    print(f"[MASTER] En écoute UDP sur le port {args.port}...")

    kf = Kalman3D()
    history = deque(maxlen=300)
    all_points = []
    cams_pos = {k: np.array(v["pos"], dtype=float) for k, v in CAMERAS.items()}

    try:
        while True:
            now = time.time()
            active_origins, active_dirs = [], []

            with obs_lock:
                for cam_name, obs in latest_obs.items():
                    if now - obs["t"] <= args.max_age and cam_name in calib:
                        origin = cams_pos[cam_name]
                        direction = get_ray(obs["u"], obs["v"], calib[cam_name])
                        active_origins.append(origin)
                        active_dirs.append(direction)

            if len(active_origins) >= 2:
                pos_raw, err = triangulate_rays(active_origins, active_dirs)
                if pos_raw is not None and err < 15.0:
                    pos_smooth = kf.update(pos_raw, now)
                    pt = {
                        "t": now,
                        "x": float(pos_smooth[0]),
                        "y": float(pos_smooth[1]),
                        "z": float(pos_smooth[2]),
                        "err": float(err),
                        "n_cams": len(active_origins),
                    }
                    history.append(pt)
                    all_points.append(pt)

            radar = draw_radar(history, cams_pos)
            cv2.imshow("CERBERE - Radar 3D Live", radar)
            if cv2.waitKey(30) & 0xFF == ord("q"):
                break
    finally:
        stop_event.set()
        cv2.destroyAllWindows()
        os.makedirs("outputs", exist_ok=True)
        with open("outputs/live_trajectory.json", "w", encoding="utf-8") as f:
            json.dump(all_points, f, indent=2)
        print(f"[MASTER] Trajectoire sauvegardée ({len(all_points)} points) dans outputs/live_trajectory.json")


if __name__ == "__main__":
    main()