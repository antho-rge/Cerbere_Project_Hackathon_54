from config import OUTPUT_DIR
from step1_sync_audio import run_sync
from step2_calibrate import run_calibration
from step3_detect import run_all_detections
from step4_triangulate import run_triangulation

if __name__ == "__main__":
    if not (OUTPUT_DIR / "offsets.json").exists():
        run_sync()

    if not (OUTPUT_DIR / "calibration.json").exists():
        run_calibration()

    run_all_detections()
    run_triangulation()