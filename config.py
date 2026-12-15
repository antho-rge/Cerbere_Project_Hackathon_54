from pathlib import Path
import cv2
import numpy as np

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "outputs"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

YOLO_MODEL = "yolov8n.pt"
P_LAMP = np.array([18.72, 31.27, 0.0], dtype=float)

CAMERAS = {
    "iphone15_2": {
        "label": "iPhone 15 - 2",
        "video": str(BASE_DIR / "iphone15_2.mp4"),
        "pos": [0.0, 0.0, 0.0],
        "fx": 1000.0,
        "fy": 1000.0,
        "cx": 960.0,
        "cy": 540.0,
        "sync_time_sec": 13.0,
        "roll_deg": -9.96,
        "rotate": None,
        "calib_time_s": 13.0,
        "start_s": 0.0,
        "end_s": None,
        "ignore_bottom_pct": 0.0,
    },
    "s20fe2": {
        "label": "Samsung S20 FE 2",
        "video": str(BASE_DIR / "s20fe_2.mp4"),
        "pos": [-9.21, 35.27, 0.0],
        "fx": 1000.0,
        "fy": 1000.0,
        "cx": 960.0,
        "cy": 540.0,
        "sync_time_sec": 85.0,
        "roll_deg": 0.0,
        "rotate": None,
        "calib_time_s": 85.0,
        "start_s": 0.0,
        "end_s": None,
        "ignore_bottom_pct": 0.0,
    },
}

DETECT_CFG = {
    "model_path": YOLO_MODEL,
    "target_fps": 20.0,
    "mog2_max_width": 1280,
    "mog2_var_threshold": 25,
    "min_blob_area": 12.0,
    "max_blob_area": 8000.0,
    "merge_distance": 35.0,
    "max_aspect_ratio": 5.0,
    "min_contrast": 12.0,
    "max_cands_per_frame": 25,
    "crop_size": 320,
    "yolo_conf": 0.25,
    "only_yolo": False,
    "max_track_dist": 120.0,
    "max_missed_frames": 10,
    "min_track_hits": 2,
    "min_displacement": 15.0,
    "warmup_frames": 20,
    "save_debug_video": False,
    "save_only_detections": False,
}


def deskew_roll(frame, roll_deg: float):
    if roll_deg is None or abs(roll_deg) < 1e-6:
        return frame
    h, w = frame.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), float(roll_deg), 1.0)
    return cv2.warpAffine(frame, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)


def apply_rotation(frame, rotate_code, roll_deg: float = 0.0):
    if rotate_code is not None:
        frame = cv2.rotate(frame, rotate_code)
    return deskew_roll(frame, roll_deg)