"""Train an RF spectrogram classifier (ImageNet-pretrained CNN fine-tuned on spectrograms).

Expects an ImageFolder layout:  <data>/train/<class>/*.png  and  <data>/val/<class>/*.png
(made by prep_rf.py).

  python scripts/train_rf.py --data data/rf/dronerf --model efficientnet_b0.ra_in1k --epochs 15
  python scripts/train_rf.py --data data/rf/rfuav   --model resnet18.a1_in1k

Fine-tune on your own captures later with --resume runs/rf/<name>/best.pt
"""
import argparse
import json
import time
from pathlib import Path

import timm
import torch
import torch.nn as nn
from torch.utils.data import DataLoader
from torchvision import datasets, transforms as T

p = argparse.ArgumentParser()
p.add_argument("--data", required=True)
p.add_argument("--model", default="efficientnet_b0.ra_in1k")
p.add_argument("--epochs", type=int, default=15)
p.add_argument("--bs", type=int, default=64)
p.add_argument("--lr", type=float, default=3e-4)
p.add_argument("--img", type=int, default=224)
p.add_argument("--name", default=None)
p.add_argument("--resume", default=None, help="checkpoint to start from (head re-init if classes differ)")
p.add_argument("--workers", type=int, default=8)
a = p.parse_args()

dev = "cuda" if torch.cuda.is_available() else "cpu"
name = a.name or f"{Path(a.data).name}_{a.model.split('.')[0]}"
out = Path("runs/rf") / name
out.mkdir(parents=True, exist_ok=True)

norm = T.Normalize([0.5] * 3, [0.25] * 3)
# No flips: frequency axis is meaningful. Small time-shift + SpecAugment-style erasing instead.
tf_train = T.Compose([T.Grayscale(3), T.Resize((a.img, a.img)),
                      T.RandomAffine(0, translate=(0.15, 0.0)),
                      T.ColorJitter(0.3, 0.3), T.ToTensor(), norm,
                      T.RandomErasing(p=0.5, scale=(0.02, 0.1))])
tf_val = T.Compose([T.Grayscale(3), T.Resize((a.img, a.img)), T.ToTensor(), norm])

tr = datasets.ImageFolder(Path(a.data) / "train", tf_train)
va = datasets.ImageFolder(Path(a.data) / "val", tf_val)
classes = tr.classes
print(f"{len(tr)} train / {len(va)} val, classes: {classes}")
dl_tr = DataLoader(tr, a.bs, shuffle=True, num_workers=a.workers, pin_memory=True, drop_last=True)
dl_va = DataLoader(va, a.bs, num_workers=a.workers, pin_memory=True)

model = timm.create_model(a.model, pretrained=True, num_classes=len(classes))
if a.resume:
    sd = torch.load(a.resume, map_location="cpu")["model"]
    own = model.state_dict()
    sd = {k: v for k, v in sd.items() if k in own and own[k].shape == v.shape}
    print(f"resumed {len(sd)}/{len(own)} tensors from {a.resume}")
    model.load_state_dict(sd, strict=False)
model.to(dev)

opt = torch.optim.AdamW(model.parameters(), lr=a.lr, weight_decay=0.05)
sched = torch.optim.lr_scheduler.OneCycleLR(opt, a.lr, total_steps=a.epochs * len(dl_tr), pct_start=0.1)
crit = nn.CrossEntropyLoss(label_smoothing=0.1)
scaler = torch.amp.GradScaler(enabled=dev == "cuda")

best = 0.0
for ep in range(a.epochs):
    model.train(); t0 = time.time(); tl = 0
    for x, y in dl_tr:
        x, y = x.to(dev, non_blocking=True), y.to(dev, non_blocking=True)
        with torch.autocast(dev, enabled=dev == "cuda"):
            loss = crit(model(x), y)
        opt.zero_grad(set_to_none=True)
        scaler.scale(loss).backward(); scaler.step(opt); scaler.update(); sched.step()
        tl += loss.item()
    model.eval(); correct = n = 0
    conf = torch.zeros(len(classes), len(classes), dtype=torch.long)
    with torch.no_grad(), torch.autocast(dev, enabled=dev == "cuda"):
        for x, y in dl_va:
            pred = model(x.to(dev)).argmax(1).cpu()
            correct += (pred == y).sum().item(); n += len(y)
            for t, q in zip(y, pred): conf[t, q] += 1
    acc = correct / max(n, 1)
    print(f"ep {ep + 1}/{a.epochs}  loss {tl / len(dl_tr):.3f}  val_acc {acc:.3f}  ({time.time() - t0:.0f}s)")
    if acc >= best:
        best = acc
        torch.save({"model": model.state_dict(), "arch": a.model, "classes": classes, "img": a.img}, out / "best.pt")
        (out / "confusion.json").write_text(json.dumps({"classes": classes, "matrix": conf.tolist()}))
print(f"best val_acc {best:.3f} -> {out / 'best.pt'}")
