"""Live camera recognition: finds the visitor, makes one decision per visit, and reports it."""
import json
import queue
import threading
import time
import urllib.request

import cv2

from config import LIVE_FRAME_EVERY, SERVER_URL, VISIT_TIMEOUT
from database import AUTHORIZED, REVOKED, UNRECOGNIZED, init_db, is_authorized
from events import record_decision
from face_utils import FaceDetector, LatestFrameCamera, open_camera, quality_problem
from logger import get_logger
from recognizer import Embedder, Gallery, VisitDecider

log = get_logger("detect", "detect.log")

BANNER_SECONDS = 4.0
COLORS = {AUTHORIZED: (0, 200, 0), UNRECOGNIZED: (0, 0, 255), REVOKED: (0, 140, 255)}   # BGR
IDLE_COLOR = (70, 70, 70)
WHITE = (255, 255, 255)


class FrameUploader(threading.Thread):
    """Sends the newest annotated frame to the server in the background, never blocking detection."""

    def __init__(self):
        super().__init__(daemon=True)
        self.latest = queue.Queue(maxsize=1)

    def push(self, jpeg):
        try:
            self.latest.get_nowait()          # drop the older frame
        except queue.Empty:
            pass
        try:
            self.latest.put_nowait(jpeg)
        except queue.Full:
            pass

    def run(self):
        while True:
            jpeg = self.latest.get()
            req = urllib.request.Request(f"{SERVER_URL}/entrance/frame", data=jpeg,
                                         headers={"Content-Type": "image/jpeg"}, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=1):
                    pass
            except OSError:
                time.sleep(0.5)               # server not running: retry quietly


def _text(img, text, org, color=WHITE, scale=0.6, thick=2):
    cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, color, thick, cv2.LINE_AA)


def _banner_text(status, visitor):
    if status == AUTHORIZED:
        return f"ACCESS GRANTED - {visitor}"
    if status == REVOKED:
        return f"ACCESS REVOKED - {visitor}"
    return "ACCESS DENIED - unrecognized visitor"


def _claim_enrollment():
    request = urllib.request.Request(f"{SERVER_URL}/entrance/enrollment/claim")
    try:
        with urllib.request.urlopen(request, timeout=0.25) as response:
            return json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError):
        return {"name": None, "gallery_version": 0}


def _report_enrollment(status, message):
    body = json.dumps({"status": status, "message": message}).encode("utf-8")
    request = urllib.request.Request(
        f"{SERVER_URL}/entrance/enrollment/result",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=1):
            pass
    except OSError as exc:
        log.error("Could not report enrollment result to the dashboard: %s", exc)


def run(headless=False, max_frames=None, stop_event=None, use_yunet=True):
    """Run until Q is pressed (or Ctrl+C in headless mode). stop_event is for tests."""
    init_db()
    embedder = Embedder()                     # clear errors if the model files are missing
    gallery = Gallery.load()                  # ... or if you have not trained yet
    detector = FaceDetector(use_yunet=use_yunet)
    uploader = FrameUploader()
    uploader.start()
    camera = LatestFrameCamera(open_camera)

    decider = VisitDecider()
    visit_open, last_face, visit_started = False, 0.0, 0.0
    banner = ("Waiting for a visitor", IDLE_COLOR, 0.0)      # (text, color, visible until)
    decided_color = IDLE_COLOR
    last_upload, last_enrollment_poll, gallery_version, processed, count = 0.0, 0.0, 0, 0, 0
    fps, fps_count, fps_t0, work_ms = 0.0, 0, time.time(), 0.0
    log.info("Detection started. Detector: %s. Threshold %.2f (%s).",
             detector.kind, gallery.threshold, gallery.threshold_source)
    log.info("%s", "Headless mode: press Ctrl+C to stop." if headless else "Press Q in the camera window to stop.")

    try:
        while not (stop_event is not None and stop_event.is_set()):
            if time.time() - last_enrollment_poll >= 1.0:
                last_enrollment_poll = time.time()
                command = _claim_enrollment()
                enrollment_name = command.get("name")
                version = command.get("gallery_version", 0)
                if version != gallery_version:
                    gallery = Gallery.load()
                    gallery_version = version
                    decider.reset()
                    visit_open = False
                if enrollment_name:
                    log.info("Pausing recognition to enroll '%s'.", enrollment_name)
                    camera.release()
                    if not headless:
                        cv2.destroyAllWindows()
                    try:
                        from enroll import enroll
                        from train_model import train_and_save

                        enroll(enrollment_name, use_yunet=use_yunet)
                        names, _, _ = train_and_save()
                        if enrollment_name not in names:
                            raise ValueError("Not enough usable photos were captured; at least 10 are required.")
                        gallery = Gallery.load()
                        gallery_version = version
                        decider.reset()
                        visit_open = False
                        message = f"{enrollment_name} enrolled and authorized."
                        _report_enrollment("completed", message)
                        log.info("%s", message)
                    except (Exception, SystemExit) as exc:
                        message = str(exc) or "Enrollment or training failed."
                        _report_enrollment("failed", message)
                        log.exception("Enrollment failed for '%s'.", enrollment_name)
                    finally:
                        camera = LatestFrameCamera(open_camera)
                        if not headless:
                            cv2.namedWindow("Entrance Camera")
            frame, count = camera.read(count)        # always the newest frame, never a backlog
            if frame is None:
                continue
            started = time.time()
            now = started
            processed += 1

            rows = detector.detect(frame)
            hint, outcome = "No face in view", None
            if rows:
                if not visit_open:
                    visit_started = now
                visit_open, last_face = True, now
                row = rows[0]
                x, y, w, h = (int(v) for v in row[:4])
                color = (0, 255, 255)
                if decider.decided:
                    hint, color = "Decision made - step away for a new visit", decided_color
                else:
                    aligned = embedder.align(frame, row)
                    problem = quality_problem(aligned)
                    if problem:
                        hint, color = problem, (0, 140, 255)
                    else:
                        name, score = gallery.identify(embedder.embed(aligned))
                        hint = f"{name}  {score:.2f}" if name else f"unknown  {score:.2f}"
                        outcome = decider.observe(name, score, now)
                cv2.rectangle(frame, (x, y), (x + w, y + h), color, 2)
                if detector.kind == "yunet":
                    for px, py in row[4:14].reshape(5, 2):
                        cv2.circle(frame, (int(px), int(py)), 2, color, -1)
            elif visit_open and now - last_face > VISIT_TIMEOUT:
                visit_open = False
                outcome = decider.end_visit()
                hint = "Visit ended"

            status = visitor = score = None
            if outcome is not None:
                status, visitor, score = outcome
                if status == AUTHORIZED and not is_authorized(visitor):
                    status = REVOKED                      # recognized, but access was revoked
                decided_color = COLORS[status]
                banner = (_banner_text(status, visitor), decided_color, now + BANNER_SECONDS)

            height, width = frame.shape[:2]
            if now < banner[2]:
                text, color = banner[0], banner[1]
            else:
                text = "Checking visitor..." if visit_open else "Waiting for a visitor"
                color = IDLE_COLOR
            cv2.rectangle(frame, (0, 0), (width, 44), color, -1)
            _text(frame, text, (12, 31), WHITE, 0.9, 2)
            _text(frame, hint, (12, height - 14), WHITE, 0.6, 2)

            fps_count += 1
            if now - fps_t0 >= 1.0:
                fps = fps_count / (now - fps_t0)
                fps_count, fps_t0 = 0, now
            _text(frame, f"{detector.kind}  {fps:.0f} fps  {work_ms:.0f} ms", (width - 230, height - 14), (200, 200, 200), 0.5, 1)

            if outcome is not None:
                event_id = record_decision(status, visitor, score, frame)
                log.info("Decided %.2f s after the face appeared (event %s).", now - visit_started, event_id)

            if now - last_upload >= LIVE_FRAME_EVERY:
                last_upload = now
                ok_jpg, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
                if ok_jpg:
                    uploader.push(buf.tobytes())

            work_ms = (time.time() - started) * 1000
            if not headless:
                cv2.imshow("Entrance Camera", frame)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
            if max_frames and processed >= max_frames:
                break
    except KeyboardInterrupt:
        log.info("Stopped by user.")
    finally:
        camera.release()
        if not headless:
            cv2.destroyAllWindows()
    return 0
