import json
import subprocess
from pathlib import Path
import imageio_ffmpeg
import numpy as np
from scipy.io import wavfile
from scipy.signal import correlate
from config import CAMERAS, REF_CAM, OUTPUT_DIR, AUDIO_SYNC_WINDOW_S

SR = 16000
SPEED_OF_SOUND = 343.0

def extract_audio(video_path: str, wav_path: str) -> np.ndarray:
    if not Path(video_path).exists():
        raise FileNotFoundError(f"Vidéo introuvable : {Path(video_path).resolve()}")

    cmd = [
        imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-i", video_path,
        "-t", str(AUDIO_SYNC_WINDOW_S),
        "-ac", "1", "-ar", str(SR),
        wav_path
    ]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    _, data = wavfile.read(wav_path)
    Path(wav_path).unlink(missing_ok=True)

    sig = data.astype(np.float64)
    sig -= np.mean(sig)
    norm = np.linalg.norm(sig)
    return sig / norm if norm > 0 else sig

def run_sync():
    signals = {}
    for name, info in CAMERAS.items():
        print(f"[Sync] Extraction audio : {name}...")
        wav_path = str(OUTPUT_DIR / f"{name}_tmp.wav")
        signals[name] = extract_audio(info["video"], wav_path)

    ref_sig = signals[REF_CAM]
    ref_delay = CAMERAS[REF_CAM]["shout_dist_m"] / SPEED_OF_SOUND
    offsets = {}

    for name, sig in signals.items():
        if name == REF_CAM:
            offsets[name] = 0.0
            continue

        corr = correlate(sig, ref_sig, mode="full", method="fft")
        lag_samples = int(np.argmax(corr)) - (len(ref_sig) - 1)
        raw_offset_s = lag_samples / SR

        cam_delay = CAMERAS[name]["shout_dist_m"] / SPEED_OF_SOUND
        true_offset_s = raw_offset_s - (cam_delay - ref_delay)

        offsets[name] = round(true_offset_s, 4)
        print(f"[Sync] {name} vs {REF_CAM} : brut={raw_offset_s:+.3f}s | corrigé={true_offset_s:+.3f}s")

    out_path = OUTPUT_DIR / "offsets.json"
    with open(out_path, "w") as f:
        json.dump(offsets, f, indent=2)
    print(f"[Sync] Sauvegardé -> {out_path}")

if __name__ == "__main__":
    run_sync()