import itertools
import json
from collections import defaultdict
import numpy as np
from scipy.signal import savgol_filter
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from config import CAMERAS, OUTPUT_DIR

TIME_STEP_S      = 0.05   # 20 Hz
MAX_INTERP_GAP_S = 0.30
MAX_RAY_ERROR_M  = 4.0
MAX_LINK_GAP_S   = 0.8    # Coupe le segment si trou > 0.8s (pas de traits parasites)
MAX_SPEED_MPS    = 20.0   # Rejette les sauts irréalistes
MIN_SEG_PTS      = 10     # Ignore les micro-segments (< 0.5s)
MIN_ALT_M        = 0.0
MAX_ALT_M        = 40.0
MAX_RANGE_M      = 150.0


def get_ray(cal: dict, u: float, v: float) -> np.ndarray:
    alpha = np.arctan2(u - cal["cx"], cal["fx"])
    beta = np.arctan2(cal["cy"] - v, cal["fy"])
    theta = cal["psi"] + alpha
    phi = cal["phi"] + beta
    d = np.array([
        np.cos(phi) * np.sin(theta),
        np.cos(phi) * np.cos(theta),
        np.sin(phi)
    ])
    return d / np.linalg.norm(d)


def triangulate_rays(origins: list[np.ndarray], dirs: list[np.ndarray]):
    A = np.zeros((3, 3))
    b = np.zeros(3)
    I = np.eye(3)
    for o, d in zip(origins, dirs):
        M = I - np.outer(d, d)
        A += M
        b += M @ o
    if np.linalg.cond(A) > 1e6:
        return None, float("inf")
    p3d = np.linalg.solve(A, b)

    for o, d in zip(origins, dirs):
        if np.dot(p3d - o, d) <= 0:
            return None, float("inf")

    errs = [np.linalg.norm(np.cross(p3d - o, d)) for o, d in zip(origins, dirs)]
    return p3d, float(np.mean(errs))


def build_interpolated_tracks(tracks: list[dict], offset: float):
    by_id = defaultdict(list)
    for d in tracks:
        t_rec = d["time_s"] - offset
        if t_rec > 420.0:
            continue
        by_id[d["track_id"]].append((t_rec, d["u"], d["v"], "yolo" in d["source"]))

    parsed = []
    for tid, pts in by_id.items():
        pts.sort(key=lambda x: x[0])
        if len(pts) < 6:
            continue
        ts = np.array([p[0] for p in pts])
        us = np.array([p[1] for p in pts])
        vs = np.array([p[2] for p in pts])
        n_yolo = sum(1 for p in pts if p[3])
        parsed.append({
            "tid": tid, "t": ts, "u": us, "v": vs,
            "has_yolo": n_yolo > 0, "length": len(pts),
        })
    return parsed


def sample_cam_at_time(parsed_tracks: list[dict], t: float):
    cands = []
    for tr in parsed_tracks:
        ts = tr["t"]
        if t < ts[0] or t > ts[-1]:
            continue
        idx = int(np.searchsorted(ts, t))
        if idx == 0:
            u, v = tr["u"][0], tr["v"][0]
        elif idx >= len(ts):
            u, v = tr["u"][-1], tr["v"][-1]
        else:
            t0, t1 = ts[idx - 1], ts[idx]
            if (t1 - t0) > MAX_INTERP_GAP_S:
                continue
            w = (t - t0) / max(1e-6, t1 - t0)
            u = tr["u"][idx - 1] * (1.0 - w) + tr["u"][idx] * w
            v = tr["v"][idx - 1] * (1.0 - w) + tr["v"][idx] * w
        cands.append({
            "u": float(u), "v": float(v),
            "has_yolo": tr["has_yolo"],
            "score": (1 if tr["has_yolo"] else 0, tr["length"]),
        })
    return cands


def split_and_smooth(traj: list[dict]) -> list[list[dict]]:
    """Découpe en segments continus, rejette les sauts et lisse avec Savitzky-Golay."""
    if not traj:
        return []

    segments = []
    cur = [traj[0]]

    for p in traj[1:]:
        prev = cur[-1]
        dt = p["t"] - prev["t"]
        dist = np.linalg.norm([p["east"] - prev["east"], p["north"] - prev["north"], p["up"] - prev["up"]])
        speed = dist / max(1e-3, dt)

        if dt <= MAX_LINK_GAP_S and speed <= MAX_SPEED_MPS:
            cur.append(p)
        else:
            if len(cur) >= MIN_SEG_PTS:
                segments.append(cur)
            cur = [p]
    if len(cur) >= MIN_SEG_PTS:
        segments.append(cur)

    smoothed_segments = []
    for seg in segments:
        n = len(seg)
        # Fenêtre impaire adaptée à la taille du segment (jusqu'à ~1s de lissage)
        win = min(21, n if n % 2 == 1 else n - 1)
        if win >= 5:
            e = savgol_filter([p["east"] for p in seg], win, 2)
            no = savgol_filter([p["north"] for p in seg], win, 2)
            u = savgol_filter([p["up"] for p in seg], win, 2)
            new_seg = []
            for i, p in enumerate(seg):
                new_seg.append({
                    **p,
                    "east": round(float(e[i]), 2),
                    "north": round(float(no[i]), 2),
                    "up": round(float(u[i]), 2),
                })
            smoothed_segments.append(new_seg)
        else:
            smoothed_segments.append(seg)

    return smoothed_segments


def run_triangulation():
    with open(OUTPUT_DIR / "offsets.json") as f:
        offsets = json.load(f)
    with open(OUTPUT_DIR / "calibration.json") as f:
        calib = json.load(f)

    cam_tracks = {}
    t_min, t_max = float("inf"), float("-inf")

    for name in CAMERAS:
        with open(OUTPUT_DIR / f"{name}_tracks.json") as f:
            raw_tracks = json.load(f)["tracks"]
        parsed = build_interpolated_tracks(raw_tracks, offsets[name])
        cam_tracks[name] = parsed
        if parsed:
            t_min = min(t_min, min(tr["t"][0] for tr in parsed))
            t_max = max(t_max, max(tr["t"][-1] for tr in parsed))

    if t_min >= t_max:
        print("[Triangulate] Aucune donnée exploitable.")
        return

    cam_names = list(CAMERAS.keys())
    anchors, single_rays = [], []

    for t in np.arange(t_min, t_max, TIME_STEP_S):
        rays_by_cam = {}
        for name in cam_names:
            cands = sample_cam_at_time(cam_tracks[name], t)
            if cands:
                rays_by_cam[name] = [
                    (CAMERAS[name]["pos"], get_ray(calib[name], c["u"], c["v"]), c["has_yolo"], c["score"])
                    for c in cands
                ]
        if not rays_by_cam:
            continue

        best_p3d, best_err, best_n = None, MAX_RAY_ERROR_M, 0
        active_cams = list(rays_by_cam.keys())

        if len(active_cams) >= 2:
            for k in (3, 2):
                if len(active_cams) < k:
                    continue
                for cam_combo in itertools.combinations(active_cams, k):
                    for ray_combo in itertools.product(*(rays_by_cam[c] for c in cam_combo)):
                        p3d, err = triangulate_rays([r[0] for r in ray_combo], [r[1] for r in ray_combo])
                        if p3d is None or err > MAX_RAY_ERROR_M:
                            continue
                        if np.linalg.norm(p3d) < MAX_RANGE_M and MIN_ALT_M <= p3d[2] <= MAX_ALT_M:
                            if k > best_n or (k == best_n and err < best_err):
                                best_p3d, best_err, best_n = p3d, err, k
                if best_p3d is not None:
                    break

        if best_p3d is not None:
            anchors.append({
                "t": round(float(t), 3),
                "east": float(best_p3d[0]), "north": float(best_p3d[1]), "up": float(best_p3d[2]),
                "err_m": round(best_err, 2), "n_cams": best_n,
            })
        else:
            # En mode 1 caméra, on ne garde que les pistes confirmées par YOLO
            all_cands = [
                (score, name, o, d)
                for name, rlist in rays_by_cam.items()
                for o, d, has_yolo, score in rlist if has_yolo
            ]
            if all_cands:
                all_cands.sort(key=lambda x: x[0], reverse=True)
                _, cam_name, o, d = all_cands[0]
                single_rays.append((round(float(t), 3), cam_name, o, d))

    mono_pts = []
    if anchors:
        anchor_ts = np.array([a["t"] for a in anchors])
        anchor_pos = np.array([[a["east"], a["north"], a["up"]] for a in anchors])

        for t, cam_name, o, d in single_rays:
            idx = int(np.searchsorted(anchor_ts, t))
            if idx == 0:
                ref_p = anchor_pos[0]
            elif idx >= len(anchor_ts):
                ref_p = anchor_pos[-1]
            else:
                t0, t1 = anchor_ts[idx - 1], anchor_ts[idx]
                w = (t - t0) / max(1e-6, t1 - t0)
                ref_p = anchor_pos[idx - 1] * (1.0 - w) + anchor_pos[idx] * w

            depth = float(np.dot(ref_p - o, d))
            if depth < 8.0 or depth > MAX_RANGE_M:
                depth = float(np.linalg.norm(ref_p - o))

            p3d = o + depth * d
            if np.linalg.norm(p3d) < MAX_RANGE_M and MIN_ALT_M <= p3d[2] <= MAX_ALT_M:
                mono_pts.append({
                    "t": t,
                    "east": float(p3d[0]), "north": float(p3d[1]), "up": float(p3d[2]),
                    "err_m": None, "n_cams": 1,
                })

    raw_traj = sorted(anchors + mono_pts, key=lambda x: x["t"])
    segments = split_and_smooth(raw_traj)
    flat_traj = [p for seg in segments for p in seg]

    out_path = OUTPUT_DIR / "trajectory_3d.json"
    with open(out_path, "w") as f:
        json.dump(flat_traj, f, indent=2)

    n1 = sum(1 for p in flat_traj if p["n_cams"] == 1)
    n2 = sum(1 for p in flat_traj if p["n_cams"] == 2)
    n3 = sum(1 for p in flat_traj if p["n_cams"] == 3)
    print(f"[Triangulate] {len(segments)} segments lissés | {len(flat_traj)} pts (3c:{n3}, 2c:{n2}, 1c:{n1})")

    if not flat_traj:
        return

    # --- AFFICHAGE MINIMALISTE ---
    plt.rcParams["axes.edgecolor"] = "#cccccc"
    plt.rcParams["axes.linewidth"] = 0.8

    colors = {1: "#e67e22", 2: "#1f77b4", 3: "#27ae60"}
    fig = plt.figure(figsize=(15, 5), facecolor="white")
    ax1 = fig.add_subplot(1, 3, 1)
    ax2 = fig.add_subplot(1, 3, 2)
    ax3 = fig.add_subplot(1, 3, 3, projection="3d")

    for seg in segments:
        # Trace par sous-tronçons de même niveau de confiance
        for i in range(len(seg) - 1):
            p0, p1 = seg[i], seg[i + 1]
            k = min(p0["n_cams"], p1["n_cams"])
            lw = 2.6 if k >= 2 else 1.4
            alpha = 0.95 if k >= 2 else 0.55
            c = colors[k]
            ax1.plot([p0["east"], p1["east"]], [p0["north"], p1["north"]], color=c, lw=lw, alpha=alpha)
            ax2.plot([p0["t"], p1["t"]], [p0["up"], p1["up"]], color=c, lw=lw, alpha=alpha)
            ax3.plot([p0["east"], p1["east"]], [p0["north"], p1["north"]], [p0["up"], p1["up"]], color=c, lw=lw, alpha=alpha)

    # Caméras
    cam_colors = {"iphone15": "#34495e", "s20fe": "#7f8c8d", "redmi": "#2c3e50"}
    for name, info in CAMERAS.items():
        pos = info["pos"]
        ax1.scatter(pos[0], pos[1], s=55, marker="^", color=cam_colors.get(name, "#333"), zorder=5)
        ax1.text(pos[0], pos[1] - 3.5, name, fontsize=8, ha="center", color="#444")
        ax3.scatter(pos[0], pos[1], pos[2], s=35, marker="^", color=cam_colors.get(name, "#333"))

    # Recadrage propre sur la zone de vol + caméras
    all_e = [p["east"] for p in flat_traj] + [info["pos"][0] for info in CAMERAS.values()]
    all_n = [p["north"] for p in flat_traj] + [info["pos"][1] for info in CAMERAS.values()]
    pad = 8.0
    ax1.set_xlim(min(all_e) - pad, max(all_e) + pad)
    ax1.set_ylim(min(all_n) - pad, max(all_n) + pad)
    ax1.set_aspect("equal", adjustable="box")

    for ax in (ax1, ax2):
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.grid(True, linestyle=":", alpha=0.35)

    ax1.set_title("Vue de dessus", fontsize=11, pad=10)
    ax1.set_xlabel("Est (m)", fontsize=9)
    ax1.set_ylabel("Nord (m)", fontsize=9)

    ax2.set_title("Altitude", fontsize=11, pad=10)
    ax2.set_xlabel("Temps (s)", fontsize=9)
    ax2.set_ylabel("Altitude (m)", fontsize=9)

    ax3.set_title("Trajectoire 3D", fontsize=11, pad=10)
    ax3.set_xlabel("Est (m)", fontsize=8)
    ax3.set_ylabel("Nord (m)", fontsize=8)
    ax3.set_zlabel("Alt (m)", fontsize=8)
    ax3.xaxis.pane.fill = ax3.yaxis.pane.fill = ax3.zaxis.pane.fill = False

    legend_handles = [
        Line2D([0], [0], color=colors[2], lw=2.6, label=f"2 caméras ({n2} pts)"),
        Line2D([0], [0], color=colors[1], lw=1.4, alpha=0.65, label=f"1 caméra lissé ({n1} pts)"),
    ]
    if n3 > 0:
        legend_handles.insert(0, Line2D([0], [0], color=colors[3], lw=2.6, label=f"3 caméras ({n3} pts)"))

    fig.legend(handles=legend_handles, loc="upper center", ncol=3, frameon=False, fontsize=9, bbox_to_anchor=(0.5, 0.99))
    plt.tight_layout(rect=[0, 0, 1, 0.93])
    plt.show()


if __name__ == "__main__":
    run_triangulation()