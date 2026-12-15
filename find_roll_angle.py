import argparse
import math
import cv2


def deskew_image(frame, roll_deg: float):
    """Fait pivoter l'image autour de son centre pour corriger l'inclinaison."""
    if abs(roll_deg) < 1e-6:
        return frame
    h, w = frame.shape[:2]
    center = (w / 2.0, h / 2.0)
    rot_mat = cv2.getRotationMatrix2D(center, roll_deg, 1.0)
    return cv2.warpAffine(frame, rot_mat, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)


def main():
    parser = argparse.ArgumentParser(description="Trouver l'angle de redressement à partir de 2 points horizontaux")
    parser.add_argument("--src", required=True, help="Chemin vers la vidéo")
    parser.add_argument("--time", type=float, default=10.0, help="Instant approximatif en secondes (ex: 10.0)")
    parser.add_argument("--frame", type=int, default=None, help="Ou index de frame exact (prioritaire sur --time)")
    args = parser.parse_args()

    cap = cv2.VideoCapture(args.src)
    if not cap.isOpened():
        raise RuntimeError(f"Impossible d'ouvrir la vidéo : {args.src}")

    fps = cap.get(cv2.CAP_PROP_FPS)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    target_frame = args.frame if args.frame is not None else int(round(args.time * (fps if fps > 0 else 30.0)))
    target_frame = max(0, min(target_frame, max(0, total_frames - 1)))

    cap.set(cv2.CAP_PROP_POS_FRAMES, target_frame)
    ret, frame = cap.read()
    cap.release()

    if not ret or frame is None:
        raise RuntimeError(f"Impossible de lire la frame {target_frame}")

    h, w = frame.shape[:2]
    # Mise à l'échelle d'affichage si la vidéo est en 4K/FullHD pour cliquer confortablement
    max_disp_w = 1280
    scale = min(1.0, max_disp_w / w)
    disp_w, disp_h = int(w * scale), int(h * scale)

    points_orig = []
    roll_to_apply = 0.0

    def on_mouse(event, x, y, flags, param):
        nonlocal points_orig, roll_to_apply
        if event == cv2.EVENT_LBUTTONDOWN:
            if len(points_orig) >= 2:
                points_orig = []
                roll_to_apply = 0.0

            ox = x / scale
            oy = y / scale
            points_orig.append((ox, oy))
            print(f"Point {len(points_orig)} (résolution native) : ({ox:.1f}, {oy:.1f})")

            if len(points_orig) == 2:
                (x1, y1), (x2, y2) = points_orig
                dx = x2 - x1
                dy = y2 - y1
                if abs(dx) < 1e-6 and abs(dy) < 1e-6:
                    print("Points identiques, réessaie.")
                    return

                # Angle de la droite (x1,y1)->(x2,y2) dans le repère image (y vers le bas)
                line_angle_deg = math.degrees(math.atan2(dy, dx))
                # Avec cv2.getRotationMatrix2D(center, angle, 1.0), un angle > 0 tourne dans le sens anti-horaire
                # (ce qui remonte le côté droit si dy > 0). On compense donc par +line_angle_deg.
                roll_to_apply = line_angle_deg
                print(f"Angle de la ligne : {line_angle_deg:+.2f}° -> roll_deg à mettre dans config.py : {roll_to_apply:+.2f}")

    win_name = f"Frame {target_frame}/{total_frames - 1} (fps={fps:.2f}) - Clique 2 points horizontaux"
    cv2.namedWindow(win_name, cv2.WINDOW_AUTOSIZE)
    cv2.setMouseCallback(win_name, on_mouse)

    while True:
        vis = cv2.resize(frame, (disp_w, disp_h))
        for i, (ox, oy) in enumerate(points_orig):
            px, py = int(round(ox * scale)), int(round(oy * scale))
            cv2.circle(vis, (px, py), 6, (0, 255, 255), -1)
            cv2.putText(vis, f"P{i+1}", (px + 8, py - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 2)

        if len(points_orig) == 2:
            p1 = (int(round(points_orig[0][0] * scale)), int(round(points_orig[0][1] * scale)))
            p2 = (int(round(points_orig[1][0] * scale)), int(round(points_orig[1][1] * scale)))
            cv2.line(vis, p1, p2, (0, 255, 0), 2)
            cv2.putText(vis, f"roll_deg = {roll_to_apply:+.2f} deg", (15, 30),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.75, (0, 255, 0), 2)

        cv2.imshow(win_name, vis)

        if len(points_orig) == 2:
            corrected = deskew_image(frame, roll_to_apply)
            corr_vis = cv2.resize(corrected, (disp_w, disp_h))
            # Ligne horizontale de contrôle au centre
            cv2.line(corr_vis, (0, disp_h // 2), (disp_w, disp_h // 2), (0, 200, 255), 1)
            cv2.putText(corr_vis, f"Apercu redresse (roll_deg={roll_to_apply:+.2f})", (15, 30),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.75, (0, 255, 255), 2)
            cv2.imshow("Apercu redresse", corr_vis)

        key = cv2.waitKey(20) & 0xFF
        if key in (ord("q"), 27):
            break
        elif key == ord("r"):
            points_orig = []
            roll_to_apply = 0.0
            cv2.destroyWindow("Apercu redresse")

    cv2.destroyAllWindows()
    print(f"\nRésultat final -> frame={target_frame}, roll_deg={roll_to_apply:+.2f}")


if __name__ == "__main__":
    main()