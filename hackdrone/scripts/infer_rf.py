"""Classify an RF capture (file) or a live SDR stream with a trained spectrogram model.

File:
  python scripts/infer_rf.py --ckpt runs/rf/dronerf_efficientnet_b0/best.pt capture.cs8
Live HackRF loop (re-captures every few seconds, writes runs/rf_state.json for the fusion demo):
  python scripts/infer_rf.py --ckpt ... --live hackrf --freq 2.44e9 --rate 20e6
Live RTL-SDR (max ~2.4 MHz bandwidth, only sees a slice of the 2.4 GHz band -> needs an upconverter;
it works directly for 433/868/915 MHz control links):
  python scripts/infer_rf.py --ckpt ... --live rtlsdr --freq 915e6 --rate 2.4e6

'drone probability' = 1 - P(classes whose name contains one of --negative, e.g. background/wifi/bt).
"""
import argparse
import json
import subprocess
import tempfile
import time
from pathlib import Path

import timm
import torch
from torchvision import transforms as T

from rfutils import chunks, load_iq, to_spectrogram

p = argparse.ArgumentParser()
p.add_argument("--ckpt", required=True)
p.add_argument("file", nargs="?")
p.add_argument("--fmt", default="auto")
p.add_argument("--chunk", type=int, default=2 ** 17, help="samples per spectrogram (keep = training value)")
p.add_argument("--nfft", type=int, default=256)
p.add_argument("--negative", default="background,noise,wifi,bluetooth,none")
p.add_argument("--live", choices=["hackrf", "rtlsdr"])
p.add_argument("--freq", type=float, default=2.44e9)
p.add_argument("--rate", type=float, default=20e6)
p.add_argument("--gain", type=int, default=32)
p.add_argument("--seconds", type=float, default=0.25, help="capture length per live iteration")
p.add_argument("--state", default="runs/rf_state.json")
a = p.parse_args()

dev = "cuda" if torch.cuda.is_available() else "cpu"
ck = torch.load(a.ckpt, map_location="cpu")
classes = ck["classes"]
model = timm.create_model(ck["arch"], pretrained=False, num_classes=len(classes))
model.load_state_dict(ck["model"]); model.eval().to(dev)
tf = T.Compose([T.Grayscale(3), T.Resize((ck["img"], ck["img"])), T.ToTensor(), T.Normalize([0.5] * 3, [0.25] * 3)])
neg = [i for i, c in enumerate(classes) if any(n in c.lower() for n in a.negative.split(","))]


@torch.no_grad()
def classify(x):
    imgs = [to_spectrogram(c, nfft=a.nfft) for c in chunks(x, a.chunk, max_chunks=64)]
    if not imgs:
        raise SystemExit(f"capture shorter than one chunk ({a.chunk} samples)")
    probs = model(torch.stack([tf(i) for i in imgs]).to(dev)).softmax(1).mean(0).cpu().numpy()
    p_drone = float(1 - probs[neg].sum()) if neg else float(probs.max())
    return p_drone, dict(zip(classes, probs.round(3).tolist()))


def capture(path):
    n = int(a.rate * a.seconds)
    if a.live == "hackrf":
        cmd = ["hackrf_transfer", "-r", path, "-f", str(int(a.freq)), "-s", str(int(a.rate)),
               "-l", str(a.gain), "-g", "20", "-n", str(n)]
        fmt = "hackrf"
    else:
        cmd = ["rtl_sdr", "-f", str(int(a.freq)), "-s", str(int(a.rate)), "-g", str(a.gain), "-n", str(n), path]
        fmt = "rtlsdr"
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return load_iq(path, fmt)


if a.live:
    tmp = str(Path(tempfile.gettempdir()) / "rf_live.bin")
    Path(a.state).parent.mkdir(parents=True, exist_ok=True)
    while True:
        p_drone, probs = classify(capture(tmp))
        top = max(probs, key=lambda k: probs[k])
        print(f"{time.strftime('%H:%M:%S')}  P(drone)={p_drone:.2f}  top={top} {probs[top]:.2f}")
        Path(a.state).write_text(json.dumps({"t": time.time(), "p_drone": p_drone, "top": top, "probs": probs}))
else:
    p_drone, probs = classify(load_iq(a.file, a.fmt))
    print(json.dumps({"p_drone": round(p_drone, 3), "probs": probs}, indent=2))
