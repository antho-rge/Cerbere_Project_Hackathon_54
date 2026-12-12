import json
import time
import cv2
import numpy as np
from ultralytics import YOLO
from config import CAMERAS, DETECT_CFG, OUTPUT_DIR, apply_rotation
from scipy.optimize import linear_sum_assignment


class SimpleTracker:
    def __init__(self, max_dist: float, max_missed: int, min_hits: int, min_disp: float):
        self.max_dist = max_dist
        self.max_missed = max_missed
        self.min_hits = min_hits
        self.min_disp = min_disp
        self.next_id = 1
        self.tracks = {}

    def update(self, detections: list[dict]) -> list[dict]:
        tids = list(self.tracks.keys())
        assigned_t, assigned_d = set(), set()

        if tids and detections:
            # Matrice de coût : distance entre position prédite (u+vu, v+vv) et détection
            cost = np.full((len(tids), len(detections)), 1e6, dtype=float)
            for r, tid in enumerate(tids):
                tr = self.tracks[tid]
                pred_u = tr["u"] + tr["vu"]
                pred_v = tr["v"] + tr["vv"]
                for c, det in enumerate(detections):
                    d = np.hypot(det["u"] - pred_u, det["v"] - pred_v)
                    if d < self.max_dist:
                        cost[r, c] = d

            row_ind, col_ind = linear_sum_assignment(cost)
            for r, c in zip(row_ind, col_ind):
                if cost[r, c] < self.max_dist:
                    tid = tids[r]
                    tr = self.tracks[tid]
                    det = detections[c]
                    # Lissage simple de la vitesse
                    tr["vu"] = 0.5 * tr["vu"] + 0.5 * (det["u"] - tr["u"])
                    tr["vv"] = 0.5 * tr["vv"] + 0.5 * (det["v"] - tr["v"])
                    tr.update({
                        "u": det["u"], "v": det["v"], "w": det["w"], "h": det["h"],
                        "conf": det["conf"], "source": det["source"],
                        "hits": tr["hits"] + 1, "missed": 0
                    })
                    assigned_t.add(tid)
                    assigned_d.add(c)

        for tid in tids:
            if tid not in assigned_t:
                tr = self.tracks[tid]
                tr["missed"] += 1
                # Fait avancer la position prédite pendant les frames ratées
                tr["u"] += tr["vu"]
                tr["v"] += tr["vv"]
                if tr["missed"] > self.max_missed:
                    del self.tracks[tid]

        for i, det in enumerate(detections):
            if i not in assigned_d:
                self.tracks[self.next_id] = {
                    "track_id": self.next_id, "hits": 1, "missed": 0,
                    "start_u": det["u"], "start_v": det["v"],
                    "vu": 0.0, "vv": 0.0,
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
    H, W = gray.shape
    x, y, w, h = box
    pad = 10
    x1, y1 = max(0, x - pad), max(0, y - pad)
    x2, y2 = min(W, x + w + pad), min(H, y + h + pad)
    patch = gray[y1:y2, x1:x2]
    inner = gray[y:y + h, x:x + w]
    if patch.size == 0 or inner.size == 0:
        return False
    bg = float(np.median(patch))
    return max(bg - float(np.min(inner)), float(np.max(inner)) - bg) >= min_contrast


def get_motion_candidates(fg_mask: np.ndarray, gray: np.ndarray, max_y: int, scale: float, cfg: dict):
    if max_y < fg_mask.shape[0]:
        fg_mask[max_y:, :] = 0

    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    clean = cv2.morphologyEx(fg_mask, cv2.MORPH_OPEN, kernel)
    clean = cv2.dilate(clean, kernel, iterations=1)
    contours, _ = cv2.findContours(clean, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    area_scale = scale * scale
    min_area = max(3.0, cfg["min_blob_area"] * area_scale)
    max_area = max(100.0, cfg["max_blob_area"] * area_scale)
    merge_dist = cfg["merge_distance"] * scale

    boxes = []
    for c in contours:
        area = cv2.contourArea(c)
        if min_area <= area <= max_area:
            x, y, w, h = cv2.boundingRect(c)
            ratio = max(w / max(1, h), h / max(1, w))
            if ratio <= cfg["max_aspect_ratio"] and has_local_contrast(gray, (x, y, w, h), cfg["min_contrast"]):
                boxes.append((x, y, w, h))

    merged = []
    for x, y, w, h in boxes:
        cx, cy = x + w / 2, y + h / 2
        found = False
        for i, (mx, my, mw, mh) in enumerate(merged):
            if np.hypot(cx - (mx + mw / 2), cy - (my + mh / 2)) < merge_dist:
                nx, ny = min(x, mx), min(y, my)
                merged[i] = (nx, ny, max(x + w, mx + mw) - nx, max(y + h, my + mh) - ny)
                found = True
                break
        if not found:
            merged.append((x, y, w, h))

    inv = 1.0 / scale
    return [(int(x * inv), int(y * inv), int(w * inv), int(h * inv)) for x, y, w, h in merged]


def extract_crop(frame: np.ndarray, box: tuple[int, int, int, int], crop_size: int):
    H, W = frame.shape[:2]
    x, y, w, h = box
    half = crop_size // 2
    x1 = max(0, min(W - crop_size, x + w // 2 - half))
    y1 = max(0, min(H - crop_size, y + h // 2 - half))
    return frame[y1:min(H, y1 + crop_size), x1:min(W, x1 + crop_size)], (x1, y1)


def process_video(cam_name: str, info: dict, model: YOLO, cfg: dict):
    out_json = OUTPUT_DIR / f"{cam_name}_tracks.json"
    if out_json.exists():
        print(f"[Detect] {cam_name} déjà traité ({out_json}), on passe.")
        return

    video_path = info["video"]
    rotate_code = info.get("rotate")
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise FileNotFoundError(f"Impossible d'ouvrir {video_path}")

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    duration_s = total_frames / fps if total_frames > 0 else 0.0
    stride = max(1, int(round(fps / cfg["target_fps"])))

    raw_W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    raw_H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if rotate_code in (cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE):
        W, H = raw_H, raw_W
    else:
        W, H = raw_W, raw_H

    scale = min(1.0, cfg["mog2_max_width"] / max(W, H))
    small_W, small_H = int(W * scale), int(H * scale)
    max_y_small = int(small_H * (1.0 - info.get("ignore_bottom_pct", 0.0)))

    start_s = info.get("start_s", 0.0) or 0.0
    end_s = info.get("end_s", None)
    if start_s > 0:
        cap.set(cv2.CAP_PROP_POS_MSEC, start_s * 1000.0)

    writer = None
    if cfg["save_debug_video"]:
        out_vid = str(OUTPUT_DIR / f"{cam_name}_debug.mp4")
        writer = cv2.VideoWriter(out_vid, cv2.VideoWriter_fourcc(*"mp4v"), fps / stride, (small_W, small_H))

    bg_sub = cv2.createBackgroundSubtractorMOG2(
        history=120, varThreshold=cfg["mog2_var_threshold"], detectShadows=False
    )

    res_factor = max(W, H) / 1920.0
    tracker = SimpleTracker(
        max_dist=cfg["max_track_dist"] * res_factor * (stride ** 0.5),
        max_missed=max(3, cfg["max_missed_frames"] // stride),
        min_hits=max(3, cfg["min_track_hits"] // stride),
        min_disp=cfg["min_displacement"] * res_factor,
    )

    ignored_coco = {"person", "car", "truck", "bus", "motorcycle", "bicycle"}
    aerial_coco  = {"airplane", "bird", "kite", "sports ball", "frisbee"}

    records = []
    warmup = max(12, cfg["warmup_frames"] // stride)
    raw_idx = 0
    proc_idx = 0
    t0_wall = time.time()
    last_log = t0_wall

    print(f"[Detect] {cam_name} : {W}x{H} @ {fps:.0f}fps (stride={stride}, MOG2={small_W}x{small_H}) | {start_s}s -> {end_s or f'{duration_s:.0f}s'}")

    while True:
        if not cap.grab():
            break

        raw_idx += 1
        if (raw_idx - 1) % stride != 0:
            continue

        ret, frame = cap.retrieve()
        if not ret:
            break

        time_s = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
        if end_s is not None and time_s > end_s:
            break

        frame = apply_rotation(frame, rotate_code)
        small = cv2.resize(frame, (small_W, small_H)) if scale < 1.0 else frame

        gray_small = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        blurred = cv2.GaussianBlur(gray_small, (5, 5), 0)
        fg_mask = bg_sub.apply(blurred)
        proc_idx += 1

        if proc_idx <= warmup:
            continue

        candidates = get_motion_candidates(fg_mask, gray_small, max_y_small, scale, cfg)
        frame_dets = []

        if 0 < len(candidates) <= cfg["max_cands_per_frame"]:
            crops, offsets = zip(*[extract_crop(frame, b, cfg["crop_size"]) for b in candidates])
            results = model(list(crops), imgsz=cfg["crop_size"], conf=cfg["yolo_conf"], verbose=False)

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
                    frame_dets.append({"u": u, "v": v, "w": w, "h": h, "conf": conf, "source": src})
                elif not cfg["only_yolo"] and not rejected:
                    frame_dets.append({"u": bx + bw / 2.0, "v": by + bh / 2.0, "w": float(bw), "h": float(bh), "conf": 0.5, "source": "motion"})

        tracks = tracker.update(frame_dets)

        for tr in tracks:
            records.append({
                "frame": proc_idx,
                "time_s": round(time_s, 4),
                "track_id": tr["track_id"],
                "u": round(tr["u"], 2),
                "v": round(tr["v"], 2),
                "conf": round(tr["conf"], 3),
                "source": tr["source"]
            })

        if writer and (not cfg["save_only_detections"] or len(tracks) > 0):
            vis = small.copy()
            for tr in tracks:
                color = (0, 255, 0) if "yolo" in tr["source"] else (0, 200, 255)
                x1 = int((tr["u"] - tr["w"] / 2) * scale)
                y1 = int((tr["v"] - tr["h"] / 2) * scale)
                x2 = int((tr["u"] + tr["w"] / 2) * scale)
                y2 = int((tr["v"] + tr["h"] / 2) * scale)
                cv2.rectangle(vis, (x1, y1), (x2, y2), color, 2)
                cv2.putText(vis, f"ID:{tr['track_id']} {tr['source']}", (x1, max(18, y1 - 5)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 2)
            cv2.putText(vis, f"{cam_name} t={time_s:.1f}s | tracks={len(tracks)}",
                        (12, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (255, 255, 255), 2)
            writer.write(vis)

        now = time.time()
        if now - last_log >= 2.0:
            speed = proc_idx / max(0.1, now - t0_wall)
            print(f"   [{cam_name}] t={time_s:.1f}s / {end_s or duration_s:.0f}s | {speed:.1f} img/s | cands={len(candidates)} | tracks={len(tracks)}")
            last_log = now

    cap.release()
    if writer:
        writer.release()

    with open(out_json, "w") as f:
        json.dump({"camera": cam_name, "width": W, "height": H, "tracks": records}, f, indent=2)

    print(f"[Detect] {cam_name} terminé en {time.time() - t0_wall:.1f}s : {len(records)} points -> {out_json}")


def run_all_detections():
    model = YOLO(DETECT_CFG["model_path"])
    for name, info in CAMERAS.items():
        process_video(name, info, model, DETECT_CFG)


if __name__ == "__main__":
    run_all_detections()