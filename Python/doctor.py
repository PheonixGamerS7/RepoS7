"""Checks that everything is ready and says exactly what to fix."""
import importlib.util
import json
import sys
import urllib.request

import weights
from config import ALERTS_DIR, DB_PATH, FACE_DATA_DIR, MODEL_DIR, PROJECT_ROOT, SERVER_URL

OK, WARN, FAIL = "[ OK ]", "[WARN]", "[FAIL]"


def run(check_camera=True):
    results = []

    def report(level, text):
        results.append(level)
        print(f"{level} {text}")

    report(OK if sys.version_info >= (3, 10) else FAIL,
           f"Python {sys.version.split()[0]} ({sys.executable})")

    try:
        import cv2
        report(OK, f"OpenCV {cv2.__version__}")
        have_dnn = hasattr(cv2, "FaceRecognizerSF") and hasattr(cv2, "FaceDetectorYN")
        report(OK if have_dnn else FAIL, "OpenCV face models supported" if have_dnn
               else "This OpenCV is too old for the face models. Run: pip install --upgrade opencv-contrib-python")
    except ImportError as exc:
        report(FAIL, f"OpenCV not installed ({exc}). Run setup.bat.")

    if importlib.util.find_spec("flask") is not None:
        report(OK, "Flask installed")
    else:
        report(FAIL, "Flask not installed. Run setup.bat.")

    # The two neural-network files
    if weights.is_valid("sface"):
        report(OK, "Face-recognition model (SFace) present and verified")
    elif weights.path_of("sface").exists():
        report(FAIL, "Face-recognition model is damaged. Delete it and run: python manage.py get-models")
    else:
        report(FAIL, "Face-recognition model is missing. Run: python manage.py get-models")
    if weights.is_valid("yunet"):
        report(OK, "Face-detection model (YuNet) present and verified")
    else:
        report(WARN, "Face-detection model (YuNet) missing, so the less accurate Haar detector is used. "
                     "Run: python manage.py get-models")

    # Run the models once to prove they work
    try:
        import numpy as np
        from face_utils import FaceDetector
        detector = FaceDetector()
        found = detector.detect(np.zeros((360, 640, 3), dtype=np.uint8))
        report(OK if found == [] else WARN, f"Face detector works (using {detector.kind.upper()})")
        if weights.is_valid("sface"):
            from recognizer import Embedder
            vector = Embedder().embed(np.random.default_rng(0).integers(0, 255, (112, 112, 3), dtype=np.uint8))
            report(OK if vector.shape == (128,) else FAIL, "Face recognizer works (128-number fingerprints)")
    except Exception as exc:
        report(FAIL, f"A face model could not run: {exc}")

    for folder in (FACE_DATA_DIR, MODEL_DIR, ALERTS_DIR, DB_PATH.parent):
        report(OK if folder.exists() else FAIL, f"Folder exists: {folder.relative_to(PROJECT_ROOT)}")
    try:
        from database import init_db
        init_db()
        report(OK, "Database ready (Database/security.db)")
    except Exception as exc:
        report(FAIL, f"Database problem: {exc}")

    people = sorted(p.name for p in FACE_DATA_DIR.iterdir() if p.is_dir()) if FACE_DATA_DIR.exists() else []
    if not people:
        report(WARN, "No one enrolled yet. Run: python manage.py enroll YourName")
    for name in people:
        files = list((FACE_DATA_DIR / name).glob("*.png"))
        old_format = False
        if files:
            import cv2
            sample = cv2.imread(str(files[0]), cv2.IMREAD_COLOR)
            old_format = sample is None or sample.shape != (112, 112, 3)
        if old_format:
            report(WARN, f"{name}: photos are from the old version. Run: python manage.py enroll {name} --reset")
        elif len(files) >= 30:
            report(OK, f"{name}: {len(files)} face photos")
        else:
            report(WARN, f"{name}: only {len(files)} face photos (30 or more recommended)")
    if people and len(people) < 2:
        report(WARN, "Enroll a second person to calibrate the threshold automatically")

    gallery_file = MODEL_DIR / "gallery.npz"
    if gallery_file.exists():
        try:
            from recognizer import Gallery
            gallery = Gallery.load()
            report(OK, f"Trained model loaded: {len(gallery.names)} people, "
                       f"threshold {gallery.threshold:.2f} ({gallery.threshold_source})")
            newest = max((f.stat().st_mtime for p in people for f in (FACE_DATA_DIR / p).glob("*.png")),
                         default=0)
            if newest > gallery_file.stat().st_mtime:
                report(WARN, "Photos changed after the last training. Run: python manage.py train")
        except Exception as exc:
            report(FAIL, f"Trained model could not be loaded: {exc}. Run: python manage.py train")
    else:
        report(WARN, "No trained model yet. Run: python manage.py train")

    if check_camera:
        try:
            from face_utils import open_camera
            cap = open_camera()
            ok, frame = cap.read() if cap.isOpened() else (False, None)
            cap.release()
            if ok:
                report(OK, f"Camera works ({frame.shape[1]}x{frame.shape[0]})")
            else:
                report(FAIL, "Camera gave no image. Check CAMERA_INDEX in config.py and close other camera apps.")
        except Exception as exc:
            report(FAIL, f"Camera check failed: {exc}")
    else:
        report(WARN, "Camera check skipped (--no-camera)")

    try:
        with urllib.request.urlopen(f"{SERVER_URL}/api/status", timeout=1.5) as resp:
            data = json.load(resp)
        cam = "online" if data.get("camera_online") else "offline"
        report(OK, f"Server running at {SERVER_URL} (camera {cam})")
    except Exception:
        report(WARN, "Server not running. Start it with: python manage.py serve")

    failures = results.count(FAIL)
    print()
    print("All required checks passed." if failures == 0 else f"{failures} problem(s) to fix (shown as [FAIL]).")
    return 0 if failures == 0 else 1
