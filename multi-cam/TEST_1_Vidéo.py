import subprocess
from pathlib import Path
import cv2
import imageio_ffmpeg
import numpy as np
from scipy.io import wavfile
from ultralytics import YOLO

# --- PARAMÈTRES ---
VIDEO_PATH      = "iphone15.mp4"
MANUAL_START_S  = 143.0          # 2min23 (mets None pour chercher le cri entre 120s et 130s)
SEARCH_START_S  = 120
SEARCH_END_S    = 130
END_AFTER_S     = None           # Ex: 30.0 pour couper 30s après le départ
SHOW_LIVE       = True           # Touche 'q' pour quitter
OUT_VIDEO       = "iphone15_debug.mp4"

# Détection (sensibilité fortement réduite)
MODEL_PATH         = "yolo11n.pt"
ONLY_YOLO          = False       # Passer à True pour zéro fallback "motion"
WARMUP_FRAMES      = 45          # 1.5s de chauffe MOG2
MOG2_VAR_THRESHOLD = 90          # Très strict contre nuages et variations d'exposition
MIN_BLOB_AREA      = 12
MAX_BLOB_AREA      = 1500
MAX_ASPECT_RATIO   = 2.8         # Rejette les formes allongées (branches/poteaux)
MIN_CONTRAST       = 22.0        # Écart de luminosité min entre cible et ciel autour
MERGE_DIST         = 35
CROP_SIZE          = 320
YOLO_IMGSZ         = 640
YOLO_CONF          = 0.18
IGNORE_BOTTOM_PCT  = 0.50        # Ignore les 50% du bas

# Tracker strict
MAX_TRACK_DIST     = 70.0
MAX_MISSED         = 6
MIN_HITS           = 10          # Doit être suivi au moins 10 frames
MIN_DISPLACEMENT   = 80.0        # Doit parcourir au moins 80 px (élimine les branches qui vibrent)


def find_shout_timestamp(video_path: str, start_s: int, end_s: int) -> float:
    if not Path(video_path).exists():
        raise FileNotFoundError(f"Vidéo introuvable : {Path(video_path).resolve()}")

    wav_path = "tmp_audio_test.wav"
    sr = 16000
    duration = max(1, end_s - start_s)
    cmd = [
        imageio_ffmpeg.get_ffmpeg_exe(), "-y",
        "-ss", str(start_s), "-i", video_path, "-t", str(duration),
        "-ac", "1", "-ar", str(sr),
        wav_path
    ]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

    _, data = wavfile.read(wav_path)
    Path(wav_path).unlink(missing_ok=True)

    sig = data.astype(np.float64)
    win = int(0.1 * sr)
    n_wins = len(sig) // win
    if n_wins == 0:
        return float(start_s)

    rms = np.sqrt(np.mean(sig[:n_wins * win].reshape(n_wins, win) ** 2, axis=1))
    peak_idx = int(np.argmax(rms))
    return round(start_s + peak_idx * 0.1, 2)


class SimpleTracker:
    def __init__(self, max_dist, max_missed, min_hits, min_disp):
        self.max_dist = max_dist
        self.max_missed = max_missed
        self.min_hits = min_hits
        self.min_disp = min_disp
        self.next_id = 1
        self.tracks = {}

    def update(self, detections):
        assigned_t, assigned_d = set(), set()
        for tid, tr in self.tracks.items():
            best_i, best_d = None, self.max_dist
            for i, det in enumerate(detections):
                if i in assigned_d:
                    continue
                d = np.hypot(det["u"] - tr["u"], det["v"] - tr["v"])
                if d < best_d:
                    best_d, best_i = d, i
            if best_i is not None:
                det = detections[best_i]
                tr.update({
                    "u": det["u"], "v": det["v"], "w": det["w"], "h": det["h"],
                    "conf": det["conf"], "source": det["source"],
                    "hits": tr["hits"] + 1, "missed": 0
                })
                assigned_t.add(tid)
                assigned_d.add(best_i)

        for tid in list(self.tracks):
            if tid not in assigned_t:
                self.tracks[tid]["missed"] += 1
                if self.tracks[tid]["missed"] > self.max_missed:
                    del self.tracks[tid]

        for i, det in enumerate(detections):
            if i not in assigned_d:
                self.tracks[self.next_id] = {
                    "id": self.next_id, "hits": 1, "missed": 0,
                    "start_u": det["u"], "start_v": det["v"],
                    **det
                }
                self.next_id += 1

        valid = []
        for t in self.tracks.values():
            if t["hits"] >= self.min_hits and t["missed"] == 0:
                disp = np.hypot(t["u"] - t["start_u"], t["v"] - t["start_v"])
                if "yolo" in t["source"] or disp >= self.min_disp:
                    valid.append(t.copy())
        return valid


def has_local_contrast(gray: np.ndarray, box: tuple[int, int, int, int], min_contrast: float) -> bool:
    """Vérifie que l'objet contraste nettement avec son voisinage immédiat (filtre les nuages)."""
    H, W = gray.shape
    x, y, w, h = box
    pad = 12
    x1, y1 = max(0, x - pad), max(0, y - pad)
    x2, y2 = min(W, x + w + pad), min(H, y + h + pad)

    patch = gray[y1:y2, x1:x2]
    inner = gray[y:y + h, x:x + w]
    if patch.size == 0 or inner.size == 0:
        return False

    # Compare le pixel le plus sombre du candidat à la médiane du fond autour
    bg_median = float(np.median(patch))
    obj_min = float(np.min(inner))
    return (bg_median - obj_min) >= min_contrast


def get_candidates(fg_mask: np.ndarray, gray: np.ndarray, max_y: int):
    fg_mask[max_y:, :] = 0

    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    clean = cv2.morphologyEx(fg_mask, cv2.MORPH_OPEN, kernel)
    clean = cv2.dilate(clean, kernel, iterations=1)
    contours, _ = cv2.findContours(clean, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    boxes = []
    for c in contours:
        area = cv2.contourArea(c)
        if MIN_BLOB_AREA <= area <= MAX_BLOB_AREA:
            x, y, w, h = cv2.boundingRect(c)
            ratio = max(w / max(1, h), h / max(1, w))
            if ratio <= MAX_ASPECT_RATIO and has_local_contrast(gray, (x, y, w, h), MIN_CONTRAST):
                boxes.append((x, y, w, h))

    merged = []
    for x, y, w, h in boxes:
        cx, cy = x + w / 2, y + h / 2
        found = False
        for i, (mx, my, mw, mh) in enumerate(merged):
            if np.hypot(cx - (mx + mw / 2), cy - (my + mh / 2)) < MERGE_DIST:
                nx, ny = min(x, mx), min(y, my)
                merged[i] = (nx, ny, max(x + w, mx + mw) - nx, max(y + h, my + mh) - ny)
                found = True
                break
        if not found:
            merged.append((x, y, w, h))
    return merged


def extract_crop(frame, box):
    H, W = frame.shape[:2]
    x, y, w, h = box
    half = CROP_SIZE // 2
    x1 = max(0, min(W - CROP_SIZE, x + w // 2 - half))
    y1 = max(0, min(H - CROP_SIZE, y + h // 2 - half))
    return frame[y1:min(H, y1 + CROP_SIZE), x1:min(W, x1 + CROP_SIZE)], (x1, y1)


def main():
    if MANUAL_START_S is not None:
        shout_s = float(MANUAL_START_S)
    else:
        shout_s = find_shout_timestamp(VIDEO_PATH, SEARCH_START_S, SEARCH_END_S)

    start_s = max(0.0, shout_s - 1.5)
    end_s = (shout_s + END_AFTER_S) if END_AFTER_S is not None else None
    print(f"[Info] Départ cible = {shout_s:.2f}s -> lecture à {start_s:.2f}s")

    cap = cv2.VideoCapture(VIDEO_PATH)
    if not cap.isOpened():
        raise FileNotFoundError(f"Impossible d'ouvrir {VIDEO_PATH}")

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    max_y = int(H * (1.0 - IGNORE_BOTTOM_PCT))

    cap.set(cv2.CAP_PROP_POS_MSEC, start_s * 1000.0)

    writer = None
    if OUT_VIDEO:
        writer = cv2.VideoWriter(OUT_VIDEO, cv2.VideoWriter_fourcc(*"mp4v"), fps, (W, H))

    model = YOLO(MODEL_PATH)
    bg_sub = cv2.createBackgroundSubtractorMOG2(history=200, varThreshold=MOG2_VAR_THRESHOLD, detectShadows=False)
    tracker = SimpleTracker(MAX_TRACK_DIST, MAX_MISSED, MIN_HITS, MIN_DISPLACEMENT)

    ignored_coco = {"person", "car", "truck", "bus", "motorcycle", "bicycle"}
    aerial_coco  = {"airplane", "bird", "kite", "sports ball", "frisbee"}

    n_frames, n_with_det, n_yolo, n_motion = 0, 0, 0, 0
    max_hits_by_id = {}
    t_s = start_s

    while True:
        ret, frame = cap.read()
        if not ret:
            break

        t_s = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
        if end_s is not None and t_s > end_s:
            break

        # Flou léger avant MOG2 pour éliminer le bruit capteur et les micro-vibrations
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        blurred = cv2.GaussianBlur(gray, (5, 5), 0)
        fg_mask = bg_sub.apply(blurred)
        n_frames += 1

        if n_frames <= WARMUP_FRAMES:
            if writer:
                writer.write(frame)
            continue

        candidates = get_candidates(fg_mask, gray, max_y)
        dets = []

        if candidates:
            crops, offsets = zip(*[extract_crop(frame, b) for b in candidates])
            results = model(list(crops), imgsz=YOLO_IMGSZ, conf=YOLO_CONF, verbose=False)

            for box, (ox, oy), res in zip(candidates, offsets, results):
                bx, by, bw, bh = box
                hit, rejected = None, False
                if len(res.boxes) > 0:
                    top = res.boxes[0]
                    cls_name = model.names[int(top.cls[0])]
                    conf = float(top.conf[0])
                    x1, y1, x2, y2 = top.xyxy[0].tolist()
                    if cls_name in ignored_coco:
                        rejected = True
                    elif cls_name in aerial_coco:
                        hit = (ox + (x1 + x2) / 2, oy + (y1 + y2) / 2, x2 - x1, y2 - y1, conf, f"yolo:{cls_name}")

                if hit:
                    u, v, w, h, conf, src = hit
                    dets.append({"u": u, "v": v, "w": w, "h": h, "conf": conf, "source": src})
                elif not ONLY_YOLO and not rejected:
                    dets.append({"u": bx + bw / 2.0, "v": by + bh / 2.0, "w": float(bw), "h": float(bh), "conf": 0.5, "source": "motion"})

        tracks = tracker.update(dets)
        if tracks:
            n_with_det += 1

        cv2.line(frame, (0, max_y), (W, max_y), (0, 0, 255), 2)

        for tr in tracks:
            max_hits_by_id[tr["id"]] = max(max_hits_by_id.get(tr["id"], 0), tr["hits"])
            if "yolo" in tr["source"]:
                n_yolo += 1
                color = (0, 255, 0)
            else:
                n_motion += 1
                color = (0, 200, 255)

            x1, y1 = int(tr["u"] - tr["w"] / 2), int(tr["v"] - tr["h"] / 2)
            x2, y2 = int(tr["u"] + tr["w"] / 2), int(tr["v"] + tr["h"] / 2)
            cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
            cv2.putText(frame, f"ID:{tr['id']} {tr['source']}", (x1, max(20, y1 - 6)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)

        cv2.putText(frame, f"t={t_s:.2f}s | cands={len(candidates)} | tracks={len(tracks)}",
                    (15, 45), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)

        if writer:
            writer.write(frame)

        if SHOW_LIVE:
            disp = cv2.resize(frame, (1280, int(1280 * H / W))) if W > 1280 else frame
            cv2.imshow("Test iPhone 15 (q pour quitter)", disp)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break

    cap.release()
    if writer:
        writer.release()
    cv2.destroyAllWindows()

    analysed = max(1, n_frames - WARMUP_FRAMES)
    print("\n--- BILAN ---")
    print(f"Frames analysées     : {analysed} (de {start_s:.1f}s à {t_s:.1f}s)")
    print(f"Frames avec cible    : {n_with_det} ({100 * n_with_det / analysed:.1f}%)")
    print(f"Points YOLO / Motion : {n_yolo} / {n_motion}")
    print(f"Pistes uniques       : {len(max_hits_by_id)} (plus longue : {max(max_hits_by_id.values(), default=0)} frames)")


if __name__ == "__main__":
    main()