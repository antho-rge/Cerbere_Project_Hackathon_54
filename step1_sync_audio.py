import json
from config import CAMERAS, OUTPUT_DIR


def run_sync():
    # Avec t_rec = time_s - offset dans step4, mettre offset = sync_time_sec
    # cale l'instant du lâcher (13s iPhone / 85s S20 FE) à t_rec = 0.0s.
    offsets = {}
    for name, info in CAMERAS.items():
        sync_t = float(info.get("sync_time_sec", 0.0))
        offsets[name] = round(sync_t, 4)
        print(f"[Sync] {name} : sync_time_sec={sync_t:+.3f}s -> offset={offsets[name]:+.4f}s")

    out_path = OUTPUT_DIR / "offsets.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(offsets, f, indent=2)
    print(f"[Sync] Sauvegardé -> {out_path}")


if __name__ == "__main__":
    run_sync()