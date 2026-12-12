"""Fine-tune a pretrained YOLO on drone images.

  python scripts/train_optical.py                      # yolo26s, 1 class 'drone', all prepared sets
  python scripts/train_optical.py --model models/yolo26n.pt --imgsz 960 --epochs 30
  python scripts/train_optical.py --fraction 0.2 --epochs 5   # quick smoke test

8 GB GPU (RTX 3070 laptop): batch 16 @ 640 for 's', ~8 @ 960. Use batch=-1 to auto-fit.
"""
import argparse

from ultralytics import YOLO

p = argparse.ArgumentParser()
p.add_argument("--model", default="models/yolo26s.pt")
p.add_argument("--data", default="data/optical/drones.yaml")
p.add_argument("--imgsz", type=int, default=640)
p.add_argument("--epochs", type=int, default=40)
p.add_argument("--batch", type=int, default=-1)
p.add_argument("--fraction", type=float, default=1.0, help="use a fraction of the train set (fast iterations)")
p.add_argument("--name", default="drone")
a = p.parse_args()

YOLO(a.model).train(
    data=a.data, imgsz=a.imgsz, epochs=a.epochs, batch=a.batch, fraction=a.fraction,
    project="runs/optical", name=a.name, exist_ok=True,
    workers=8, cache=False, patience=10, cos_lr=True, close_mosaic=5,
    # drones are small: keep scale aug moderate, no vertical flip (sky is up)
    scale=0.5, fliplr=0.5, flipud=0.0, mosaic=1.0,
)
