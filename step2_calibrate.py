import json
import cv2
import numpy as np
from config import CAMERAS, P_LAMP, OUTPUT_DIR, apply_rotation


def get_click(video_path: str, cam_name: str, calib_time_s: float, rotate_code, roll_deg: float):
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise FileNotFoundError(f"Impossible d'ouvrir {video_path}")

    cap.set(cv2.CAP_PROP_POS_MSEC, calib_time_s * 1000.0)
    ret, frame = cap.read()
    if not ret:
        cap.set(cv2.CAP_PROP_POS_MSEC, 0.0)
        ret, frame = cap.read()
    cap.release()

    if not ret:
        raise RuntimeError(f"Impossible de lire une frame de {video_path}")

    frame = apply_rotation(frame, rotate_code, roll_deg)
    H, W = frame.shape[:2]
    clicked = []

    def on_mouse(event, x, y, flags, param):
        if event == cv2.EVENT_LBUTTONDOWN:
            clicked.clear()
            clicked.append((x, y))
            disp = frame.copy()
            cv2.circle(disp, (x, y), 8, (0, 0, 255), -1)
            cv2.imshow(win, disp)

    win = f"Clique sur la reference ({cam_name}) puis appuie sur une touche"
    cv2.namedWindow(win, cv2.WINDOW_NORMAL)
    scale = min(1280 / W, 850 / H, 1.0)
    cv2.resizeWindow(win, int(W * scale), int(H * scale))
    cv2.setMouseCallback(win, on_mouse)
    cv2.imshow(win, frame)
    cv2.waitKey(0)
    cv2.destroyAllWindows()

    if not clicked:
        raise ValueError(f"Aucun clic enregistré pour {cam_name}")
    return clicked[0][0], clicked[0][1], W, H


def run_calibration():
    calib = {}
    for name, info in CAMERAS.items():
        u_ref, v_ref, W, H = get_click(
            info["video"],
            name,
            info.get("calib_time_s", 150.0),
            info.get("rotate"),
            info.get("roll_deg", 0.0),
        )
        cx = info.get("cx", W / 2.0)
        cy = info.get("cy", H / 2.0)
        fx = info.get("fx", 0.85 * max(W, H))
        fy = info.get("fy", 0.85 * max(W, H))

        vec = P_LAMP - np.array(info["pos"], dtype=float)
        dist_h = np.hypot(vec[0], vec[1])
        theta_ref = np.arctan2(vec[0], vec[1])
        phi_ref = np.arctan2(vec[2], dist_h)

        alpha_ref = np.arctan2(u_ref - cx, fx)
        beta_ref = np.arctan2(cy - v_ref, fy)

        calib[name] = {
            "w": W, "h": H, "cx": cx, "cy": cy, "fx": fx, "fy": fy,
            "u_ref": u_ref, "v_ref": v_ref,
            "psi": float(theta_ref - alpha_ref),
            "phi": float(phi_ref - beta_ref),
        }
        print(
            f"[Calib] {name} : u={u_ref}, v={v_ref} -> "
            f"azimut={np.degrees(calib[name]['psi']):.1f}°, élév={np.degrees(calib[name]['phi']):.1f}°"
        )

    out_path = OUTPUT_DIR / "calibration.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(calib, f, indent=2)
    print(f"[Calib] Sauvegardée -> {out_path}")


if __name__ == "__main__":
    run_calibration()