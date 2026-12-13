from pathlib import Path
import cv2
import numpy as np

OUTPUT_DIR = Path("outputs")
OUTPUT_DIR.mkdir(exist_ok=True)

def dms_to_dd(d: float, m: float, s: float) -> float:
    return d + m / 60.0 + s / 3600.0

def gps_to_enu(lat: float, lon: float, alt: float, lat0: float, lon0: float, alt0: float = 0.0) -> np.ndarray:
    R = 6378137.0
    dlat = np.radians(lat - lat0)
    dlon = np.radians(lon - lon0)
    east = R * dlon * np.cos(np.radians(lat0))
    north = R * dlat
    up = alt - alt0
    return np.array([east, north, up], dtype=float)

def apply_rotation(frame: np.ndarray, rotate_code):
    return cv2.rotate(frame, rotate_code) if rotate_code is not None else frame

# Origine du repère local (iPhone 15)
LAT0 = dms_to_dd(48, 48, 40.55)
LON0 = dms_to_dd(7, 50, 15.63)

# Lampadaire de référence
LAMP_LAT = 48.812879
LAMP_LON = 7.838261
LAMP_H   = 8.0
P_LAMP   = gps_to_enu(LAMP_LAT, LAMP_LON, LAMP_H, LAT0, LON0)

CAMERAS = {
    "iphone15": {
        "video": "iphone15.mp4",
        "pos": gps_to_enu(dms_to_dd(48, 48, 40.55), dms_to_dd(7, 50, 15.63), 1.2, LAT0, LON0),
        "shout_dist_m": 27.0,
        "start_s": 135.0,
        "end_s": 400.0,
        "calib_time_s": 150.0,
        "ignore_bottom_pct": 0.0,
        "rotate": None,
    },
    "s20fe": {
        "video": "s20fe.mp4",
        "pos": gps_to_enu(48.811149, 7.837998, 1.2, LAT0, LON0),
        "shout_dist_m": 1.0,
        "start_s": 135.0,
        "end_s": None,
        "calib_time_s": 150.0,
        "ignore_bottom_pct": 0.0,
        "rotate": None,
    },
    "redmi": {
        "video": "redmi.mp4",
        "pos": gps_to_enu(dms_to_dd(48, 48, 41.0), dms_to_dd(7, 50, 18.6), 1.2, LAT0, LON0),
        "shout_dist_m": 45.5,
        "start_s": 190.0,
        "end_s": None,
        "calib_time_s": 200.0,
        "ignore_bottom_pct": 0.0,
        "rotate": cv2.ROTATE_90_CLOCKWISE,  # Changer en ROTATE_90_COUNTERCLOCKWISE si inversé
    },
}

REF_CAM = "s20fe"
AUDIO_SYNC_WINDOW_S = 220

# Détection 2D assouplie (le filtrage strict se fait maintenant en 3D)
DETECT_CFG = {
    "model_path": "yolo11n.pt",
    "only_yolo": False,
    "target_fps": 15.0,
    "mog2_max_width": 1280,
    "max_cands_per_frame": 15,
    "warmup_frames": 30,
    "mog2_var_threshold": 45,
    "min_blob_area": 6,
    "max_blob_area": 2500,
    "max_aspect_ratio": 3.5,
    "min_contrast": 12.0,
    "merge_distance": 35,
    "crop_size": 320,
    "yolo_conf": 0.15,
    "max_track_dist": 85.0,
    "max_missed_frames": 8,
    "min_track_hits": 6,
    "min_displacement": 25.0,
    "save_debug_video": True,
    "save_only_detections": True,
}