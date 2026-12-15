import itertools
import json
import numpy as np
from config import CAMERAS, P_LAMP, OUTPUT_DIR
from step4_triangulate import (
    TIME_STEP_S,
    build_interpolated_tracks,
    sample_cam_at_time,
)


def ray_from_cam(cam_pos, cal, u, v):
    alpha = np.arctan2(u - cal["cx"], cal["fx"])
    beta = np.arctan2(cal["cy"] - v, cal["fy"])
    theta = cal["psi"] + alpha
    phi = cal["phi"] + beta
    d = np.array([
        np.cos(phi) * np.sin(theta),
        np.cos(phi) * np.cos(theta),
        np.sin(phi),
    ])
    return d / np.linalg.norm(d)


def recalc_cal_for_lamp(cal, cam_pos, lamp_pos):
    vec = np.array(lamp_pos, dtype=float) - np.array(cam_pos, dtype=float)
    dist_h = np.hypot(vec[0], vec[1])
    theta_ref = np.arctan2(vec[0], vec[1])
    phi_ref = np.arctan2(vec[2], dist_h)

    alpha_ref = np.arctan2(cal["u_ref"] - cal["cx"], cal["fx"])
    beta_ref = np.arctan2(cal["cy"] - cal["v_ref"], cal["fy"])

    c = dict(cal)
    c["psi"] = float(theta_ref - alpha_ref)
    c["phi"] = float(phi_ref - beta_ref)
    return c


def intersect_two(o1, d1, o2, d2):
    A = (np.eye(3) - np.outer(d1, d1)) + (np.eye(3) - np.outer(d2, d2))
    b = (np.eye(3) - np.outer(d1, d1)) @ o1 + (np.eye(3) - np.outer(d2, d2)) @ o2
    p3d = np.linalg.lstsq(A, b, rcond=None)[0]
    err = 0.5 * (np.linalg.norm(np.cross(p3d - o1, d1)) + np.linalg.norm(np.cross(p3d - o2, d2)))
    return p3d, float(err)


def main():
    with open(OUTPUT_DIR / "offsets.json", encoding="utf-8") as f:
        offsets = json.load(f)
    with open(OUTPUT_DIR / "calibration.json", encoding="utf-8") as f:
        calib = json.load(f)

    cam_names = list(CAMERAS.keys())
    c1, c2 = cam_names[0], cam_names[1]

    with open(OUTPUT_DIR / f"{c1}_tracks.json", encoding="utf-8") as f:
        t1 = build_interpolated_tracks(json.load(f)["tracks"], offsets[c1])
    with open(OUTPUT_DIR / f"{c2}_tracks.json", encoding="utf-8") as f:
        t2 = build_interpolated_tracks(json.load(f)["tracks"], offsets[c2])

    t_start = max(min(tr["t"][0] for tr in t1), min(tr["t"][0] for tr in t2))
    t_end = min(max(tr["t"][-1] for tr in t1), max(tr["t"][-1] for tr in t2))

    # Échantillonne quelques instants de chevauchement pour aller vite
    ts = np.arange(t_start, t_end, TIME_STEP_S * 4)
    pairs = []
    for t in ts:
        s1 = sample_cam_at_time(t1, float(t))
        s2 = sample_cam_at_time(t2, float(t))
        if s1 and s2:
            # Garde la meilleure piste par caméra sur ce pas
            b1 = max(s1, key=lambda x: x["score"])
            b2 = max(s2, key=lambda x: x["score"])
            pairs.append((b1["u"], b1["v"], b2["u"], b2["v"]))

    print(f"Paires temporelles échantillonnées : {len(pairs)}")
    if not pairs:
        return

    o1 = np.array(CAMERAS[c1]["pos"], dtype=float)
    base_lamp = np.array(P_LAMP, dtype=float)
    base_o2 = np.array(CAMERAS[c2]["pos"], dtype=float)

    best = (float("inf"), base_lamp, base_o2, 0)

    # Grille légère autour de P_LAMP et pos de la 2e caméra
    lamp_deltas = np.linspace(-15, 15, 7)
    cam2_deltas = np.linspace(-10, 10, 5)

    for dle, dln in itertools.product(lamp_deltas, lamp_deltas):
        lamp_try = base_lamp + np.array([dle, dln, 0.0])
        cal1_try = recalc_cal_for_lamp(calib[c1], o1, lamp_try)

        for d2e, d2n in itertools.product(cam2_deltas, cam2_deltas):
            o2_try = base_o2 + np.array([d2e, d2n, 0.0])
            cal2_try = recalc_cal_for_lamp(calib[c2], o2_try, lamp_try)

            errs = []
            good = 0
            for u1, v1, u2, v2 in pairs:
                d1 = ray_from_cam(o1, cal1_try, u1, v1)
                d2 = ray_from_cam(o2_try, cal2_try, u2, v2)
                p3d, err = intersect_two(o1, d1, o2_try, d2)
                if np.linalg.norm(p3d) < 200 and -20 <= p3d[2] <= 80:
                    errs.append(err)
                    if err < 3.0:
                        good += 1

            if errs:
                med_err = float(np.median(errs))
                # Score combinant faible erreur médiane et plus de points < 8m
                score = med_err - 0.25 * good
                if score < best[0]:
                    best = (score, lamp_try, o2_try, good)

    _, best_lamp, best_o2, best_good = best
    print("\n=== MEILLEURE ESTIMATION ===")
    print(f"P_LAMP suggéré ({c1} origine) : [{best_lamp[0]:.2f}, {best_lamp[1]:.2f}, {best_lamp[2]:.2f}]")
    print(f"{c2} pos suggérée                 : [{best_o2[0]:.2f}, {best_o2[1]:.2f}, {best_o2[2]:.2f}]")
    print(f"Paires avec err < 8m           : {best_good}/{len(pairs)}")


if __name__ == "__main__":
    main()