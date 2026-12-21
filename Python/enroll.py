"""Guided face enrollment: saves sharp, well-lit, aligned face photos while the person changes pose."""
import re
import shutil
import time

import cv2

from config import ENROLL_INTERVAL, ENROLL_MIN_FACE_PX, FACE_DATA_DIR
from face_utils import FaceDetector, LatestFrameCamera, open_camera, quality_problem
from logger import get_logger
from recognizer import Embedder

log = get_logger("enroll", "enroll.log")
NAME_RE = re.compile(r"^[A-Za-z0-9_-]{2,32}$")

# (instruction, photos to capture for this pose)
POSES = [
    ("Look straight at the camera", 10),
    ("Turn your head slowly LEFT", 8),
    ("Turn your head slowly RIGHT", 8),
    ("Tilt your head UP a little", 8),
    ("Tilt your head DOWN a little", 8),
    ("Move a little CLOSER", 6),
    ("Move a little BACK", 6),
    ("Neutral face, then smile", 8),
]
TOTAL = sum(n for _, n in POSES)
RED, ORANGE, GREEN, YELLOW = (0, 0, 255), (0, 140, 255), (0, 255, 0), (0, 255, 255)


def _text(img, text, org, color=(255, 255, 255), scale=0.6, thick=2):
    cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, color, thick, cv2.LINE_AA)


def enroll(name, reset=False, headless=False, max_frames=None, use_yunet=True):
    """Capture photos for `name`. Returns how many new photos were saved."""
    if not NAME_RE.match(name):
        raise ValueError("Name must be 2-32 characters: letters, digits, '_' or '-' (no spaces).")
    person_dir = FACE_DATA_DIR / name
    if reset and person_dir.exists():
        shutil.rmtree(person_dir)
    person_dir.mkdir(parents=True, exist_ok=True)
    detector = FaceDetector(use_yunet=use_yunet)
    embedder = Embedder()
    camera = LatestFrameCamera(open_camera)
    next_no = len(list(person_dir.glob("*.png")))    # continue numbering if run again
    saved_new = 0
    pose_idx, pose_done, last_save, processed, count = 0, 0, 0.0, 0, 0
    window = f"Enroll {name}"
    log.info("Enrolling '%s' (%d poses, %d photos). Detector: %s.", name, len(POSES), TOTAL, detector.kind)
    try:
        while pose_idx < len(POSES):
            frame, count = camera.read(count)
            if frame is None:
                continue
            processed += 1
            if max_frames and processed > max_frames:
                break

            rows = detector.detect(frame)
            instruction, needed = POSES[pose_idx]
            message, color = "No face detected", RED
            if len(rows) > 1 and rows[1][2] * rows[1][3] > 0.25 * rows[0][2] * rows[0][3]:
                message = "Only one person should be in view"
            elif rows:
                row = rows[0]
                aligned = embedder.align(frame, row)
                problem = quality_problem(aligned)
                if row[2] < ENROLL_MIN_FACE_PX:
                    message, color = "Move closer to the camera", ORANGE
                elif problem:
                    message, color = problem, ORANGE
                else:
                    message, color = "Good - keep the pose", GREEN
                    if time.time() - last_save >= ENROLL_INTERVAL:
                        cv2.imwrite(str(person_dir / f"{next_no:04d}.png"), aligned)
                        next_no += 1
                        saved_new += 1
                        pose_done += 1
                        last_save = time.time()
                        message = "Captured"

            for r in rows[:1]:
                x, y, w, h = (int(v) for v in r[:4])
                cv2.rectangle(frame, (x, y), (x + w, y + h), color, 2)
            height, width = frame.shape[:2]
            cv2.rectangle(frame, (0, 0), (width, 72), (30, 30, 30), -1)
            _text(frame, instruction, (12, 28), YELLOW, 0.75)
            _text(frame, f"Pose {pose_idx + 1}/{len(POSES)}   step {pose_done}/{needed}   "
                         f"total {next_no}/{TOTAL}", (12, 58))
            _text(frame, message, (12, height - 40), color, 0.7)
            _text(frame, "Press Q to stop early (progress is kept)", (12, height - 14), (200, 200, 200), 0.5, 1)

            if pose_done >= needed:
                pose_idx += 1
                pose_done = 0

            if not headless:
                cv2.imshow(window, frame)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
    finally:
        camera.release()
        if not headless:
            cv2.destroyAllWindows()

    log.info("Saved %d new photos for '%s' (%d in total).", saved_new, name, next_no)
    return saved_new
