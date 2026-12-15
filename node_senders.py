import argparse
import json
import socket
import threading
import time
import cv2
import numpy as np
from ultralytics import YOLO

# Réutilisation de tes briques existantes
from config import CAMERAS, YOLO_MODEL
from step3_detect import get_motion_candidates, SimpleTracker


class CameraStream:
    """Thread de capture dédié : garde toujours uniquement la frame la plus récente."""
    def __init__(self, src):
        self.cap = cv2.VideoCapture(src)
        self.lock = threading.Lock()
        self.frame = None
        self.timestamp = 0.0
        self.stopped = False

    def start(self):
        threading.Thread(target=self._update, daemon=True).start()
        return self

    def _update(self):
        while not self.stopped:
            ret, frame = self.cap.read()
            if not ret:
                time.sleep(0.01)
                continue
            with self.lock:
                self.frame = frame
                self.timestamp = time.time()

    def read(self):
        with self.lock:
            if self.frame is None:
                return None, 0.0
            return self.frame.copy(), self.timestamp

    def stop(self):
        self.stopped = True
        self.cap.release()


def main():
    parser = argparse.ArgumentParser(description="CERBÈRE - Nœud capteur Edge")
    parser.add_argument("--cam", required=True, help="Nom de la caméra (ex: s20fe, redmi, iphone)")
    parser.add_argument("--src", default="0", help="Index webcam (0), URL IP Webcam, ou chemin vidéo")
    parser.add_argument("--master-ip", default="127.0.0.1", help="IP du PC maître")
    parser.add_argument("--port", type=int, default=5005, help="Port UDP du PC maître")
    parser.add_argument("--show", action="store_true", help="Afficher le retour vidéo local")
    args = parser.parse_args()

    src = int(args.src) if args.src.isdigit() else args.src
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    model = YOLO(YOLO_MODEL)
    mog2 = cv2.createBackgroundSubtractorMOG2(history=300, varThreshold=25, detectShadows=False)
    tracker = SimpleTracker(max_dist=120.0, max_missed=10, min_hits=2, min_disp=15.0)

    stream = CameraStream(src).start()
    print(f"[{args.cam}] Démarré -> envoi UDP vers {args.master_ip}:{args.port}")

    last_ts = 0.0
    try:
        while True:
            frame, ts = stream.read()
            if frame is None or ts == last_ts:
                time.sleep(0.005)
                continue
            last_ts = ts

            # 1. Détection de mouvement (MOG2) + validation YOLO
            candidates = get_motion_candidates(frame, mog2)
            detections = []

            for (x, y, w, h) in candidates:
                pad = 40
                x1 = max(0, x - pad)
                y1 = max(0, y - pad)
                x2 = min(frame.shape[1], x + w + pad)
                y2 = min(frame.shape[0], y + h + pad)
                crop = frame[y1:y2, x1:x2]
                if crop.size == 0:
                    continue

                res = model.predict(crop, imgsz=320, conf=0.25, verbose=False)[0]
                if len(res.boxes) > 0:
                    best = res.boxes[0]
                    bx1, by1, bx2, by2 = best.xyxy[0].cpu().numpy()
                    cls_name = model.names[int(best.cls[0])]
                    detections.append({
                        "u": float(x1 + (bx1 + bx2) / 2.0),
                        "v": float(y1 + (by1 + by2) / 2.0),
                        "w": float(bx2 - bx1),
                        "h": float(by2 - by1),
                        "conf": float(best.conf[0]),
                        "source": f"yolo:{cls_name}",
                    })
                else:
                    # Fallback mouvement pur si pas encore classifié
                    detections.append({
                        "u": float(x + w / 2.0),
                        "v": float(y + h / 2.0),
                        "w": float(w),
                        "h": float(h),
                        "conf": 0.3,
                        "source": "mog2",
                    })

            # 2. Suivi 2D (Algorithme Hongrois)
            tracks = tracker.update(detections)

            # 3. Envoi UDP de la meilleure piste
            if tracks:
                best_track = max(tracks, key=lambda t: (1 if "yolo" in t["source"] else 0, t["conf"]))
                payload = {
                    "cam": args.cam,
                    "t": ts,
                    "u": best_track["u"],
                    "v": best_track["v"],
                    "source": best_track["source"],
                    "conf": best_track["conf"],
                }
                sock.sendto(json.dumps(payload).encode("utf-8"), (args.master_ip, args.port))

            if args.show:
                for t in tracks:
                    cv2.circle(frame, (int(t["u"]), int(t["v"])), 8, (0, 255, 0), 2)
                    cv2.putText(frame, f"ID:{t['track_id']} {t['source']}",
                                (int(t["u"]) + 10, int(t["v"])),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)
                cv2.imshow(f"CERBERE - {args.cam}", cv2.resize(frame, (960, 540)))
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
    finally:
        stream.stop()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()