"""Live demo: camera YOLO detection + RF score (from infer_rf.py --live) -> fused alert.

  # terminal 1
  python scripts/infer_rf.py --ckpt runs/rf/.../best.pt --live hackrf
  # terminal 2
  python scripts/demo_fusion.py --weights runs/optical/drone/weights/best.pt --source 0

Fusion is deliberately simple (late fusion, noisy-OR with weights):
  P = 1 - (1 - w_o * p_optical) * (1 - w_r * p_rf)
Optical gives you *where*, RF gives you *that something is transmitting* (works with no line of sight).
"""
import argparse
import json
import time
from pathlib import Path

import cv2
from ultralytics import YOLO

p = argparse.ArgumentParser()
p.add_argument("--weights", default="runs/optical/drone/weights/best.pt")
p.add_argument("--source", default="0", help="webcam index, video file, or rtsp:// url")
p.add_argument("--imgsz", type=int, default=960)
p.add_argument("--conf", type=float, default=0.25)
p.add_argument("--state", default="runs/rf_state.json")
p.add_argument("--w-opt", type=float, default=0.9)
p.add_argument("--w-rf", type=float, default=0.8)
p.add_argument("--alert", type=float, default=0.6)
a = p.parse_args()

model = YOLO(a.weights)
src = int(a.source) if a.source.isdigit() else a.source


def rf_score():
    try:
        s = json.loads(Path(a.state).read_text())
        return s["p_drone"] if time.time() - s["t"] < 3 else 0.0, s.get("top", "?")
    except Exception:
        return 0.0, "n/a"


for r in model.track(src, stream=True, imgsz=a.imgsz, conf=a.conf, persist=True, verbose=False):
    frame = r.plot()
    p_opt = float(r.boxes.conf.max()) if len(r.boxes) else 0.0
    p_rf, top = rf_score()
    fused = 1 - (1 - a.w_opt * p_opt) * (1 - a.w_rf * p_rf)
    color = (0, 0, 255) if fused >= a.alert else (0, 200, 0)
    for i, txt in enumerate([f"optical {p_opt:.2f}", f"RF {p_rf:.2f} ({top})", f"FUSED {fused:.2f}"]):
        cv2.putText(frame, txt, (10, 30 + 30 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.8, color, 2)
    if fused >= a.alert:
        cv2.rectangle(frame, (0, 0), (frame.shape[1] - 1, frame.shape[0] - 1), color, 6)
    cv2.imshow("drone detection", frame)
    if cv2.waitKey(1) & 0xFF == ord("q"):
        break
