"""Face detection, alignment checks and camera access shared by enrollment and live recognition."""
import os
import threading
import time

import cv2
import numpy as np

import weights
from config import (BRIGHTNESS_RANGE, CAMERA_INDEX, DETECT_SCORE, FRAME_HEIGHT, FRAME_WIDTH,
                    MIN_FACE_PX, MIN_SHARPNESS)
from logger import get_logger

log = get_logger("hsm")
try:                                    # OpenCV 5 prints a harmless warning on every model load
    cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)
except Exception:
    pass
HAAR_FILE = "haarcascade_frontalface_default.xml"
ALIGNED_SIZE = 112                      # the recognizer works on aligned 112x112 faces

# Where the eyes, nose and mouth corners sit inside a Haar box (used only when YuNet is missing)
_HAAR_LANDMARKS = [(0.30, 0.38), (0.70, 0.38), (0.50, 0.60), (0.35, 0.78), (0.65, 0.78)]


def haar_row(box):
    """Turn a Haar box into the same 15-number row YuNet returns, with estimated landmarks."""
    x, y, w, h = (float(v) for v in box)
    row = [x, y, w, h]
    for fx, fy in _HAAR_LANDMARKS:
        row += [x + fx * w, y + fy * h]
    row.append(1.0)
    return np.array(row, dtype=np.float32)


class FaceDetector:
    """Finds faces. Uses YuNet when its model file is present and works, otherwise the Haar detector.

    detect(frame) returns rows of 15 numbers (box, five landmarks, score), largest face first.
    """

    def __init__(self, use_yunet=True):
        self.kind = "haar"
        self._yunet = None
        self._size = None
        if use_yunet and weights.is_valid("yunet"):
            try:
                self._yunet = cv2.FaceDetectorYN.create(
                    str(weights.path_of("yunet")), "", (320, 320), DETECT_SCORE, 0.3, 500)
                self.kind = "yunet"
            except Exception as exc:
                log.warning("YuNet could not be loaded (%s). Using the Haar detector instead.", exc)
        self._haar = cv2.CascadeClassifier(cv2.data.haarcascades + HAAR_FILE)
        if self._haar.empty():
            raise RuntimeError("Could not load the Haar face detector. Reinstall opencv-contrib-python.")

    def detect(self, frame):
        if self._yunet is not None:
            try:
                return self._detect_yunet(frame)
            except Exception as exc:
                log.warning("YuNet failed (%s). Switching to the Haar detector.", exc)
                self._yunet, self.kind = None, "haar"
        return self._detect_haar(frame)

    def _detect_yunet(self, frame):
        height, width = frame.shape[:2]
        if self._size != (width, height):
            self._yunet.setInputSize((width, height))
            self._size = (width, height)
        _, found = self._yunet.detect(frame)
        if found is None:
            return []
        rows = [np.asarray(r, dtype=np.float32) for r in found
                if r[14] >= DETECT_SCORE and r[2] >= MIN_FACE_PX]
        return sorted(rows, key=lambda r: r[2] * r[3], reverse=True)

    def _detect_haar(self, frame):
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        boxes = self._haar.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5,
                                            minSize=(MIN_FACE_PX, MIN_FACE_PX))
        rows = [haar_row(b) for b in boxes]
        return sorted(rows, key=lambda r: r[2] * r[3], reverse=True)


def quality_problem(aligned):
    """None when the aligned 112x112 face is usable, otherwise a short message for the operator."""
    gray = cv2.cvtColor(aligned, cv2.COLOR_BGR2GRAY)
    if cv2.Laplacian(gray, cv2.CV_64F).var() < MIN_SHARPNESS:
        return "Too blurry - hold still"
    mean = float(gray.mean())
    low, high = BRIGHTNESS_RANGE
    if mean < low:
        return "Too dark - add light"
    if mean > high:
        return "Too bright - reduce glare"
    return None


def open_camera(index=CAMERA_INDEX):
    # DirectShow opens Windows webcams faster and more reliably
    backend = cv2.CAP_DSHOW if os.name == "nt" else cv2.CAP_ANY
    cap = cv2.VideoCapture(index, backend)
    if not cap.isOpened():
        cap = cv2.VideoCapture(index)
    if cap.isOpened():
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, FRAME_WIDTH)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, FRAME_HEIGHT)
    return cap


class LatestFrameCamera:
    """Reads the camera in a background thread and always hands out the NEWEST frame.

    A plain cap.read() loop falls behind when processing is slower than the camera, and then
    shows frames that are a second or more old. This never does.
    """

    def __init__(self, opener=open_camera):
        self._opener = opener
        self._cap = opener()
        if not self._cap.isOpened():
            raise RuntimeError("Camera did not open. Check CAMERA_INDEX in config.py "
                               "and close other apps that use the camera.")
        self._lock = threading.Lock()
        self._frame = None
        self._count = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _loop(self):
        failures = 0
        while not self._stop.is_set():
            try:
                ok, frame = self._cap.read()
            except Exception:
                ok, frame = False, None
            if not ok or frame is None:
                failures += 1
                if failures > 30:
                    log.warning("Camera stopped responding. Reconnecting...")
                    self._cap.release()
                    time.sleep(1.0)
                    self._cap = self._opener()
                    failures = 0
                time.sleep(0.01)
                continue
            failures = 0
            with self._lock:
                self._frame = frame
                self._count += 1

    def read(self, last_count=0, timeout=1.0):
        """Wait for a frame newer than last_count. Returns (frame copy, count) or (None, last_count)."""
        end = time.time() + timeout
        while time.time() < end:
            with self._lock:
                if self._frame is not None and self._count != last_count:
                    return self._frame.copy(), self._count
            time.sleep(0.002)
        return None, last_count

    def release(self):
        self._stop.set()
        self._thread.join(timeout=2.0)
        self._cap.release()
