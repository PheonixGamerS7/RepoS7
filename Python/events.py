"""Records one visit decision everywhere it matters: database, alerts, snapshot and server."""
import json
import time
import urllib.request
from datetime import datetime

import cv2

from config import ALERTS_DIR, SERVER_URL
from database import AUTHORIZED, REVOKED, UNRECOGNIZED, add_alert, log_event
from logger import get_logger

log = get_logger("detect", "detect.log")
_last_warning = 0.0


def save_snapshot(frame, status):
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    filename = f"{stamp}_{status}.jpg"
    cv2.imwrite(str(ALERTS_DIR / filename), frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
    return filename


def notify_server(event_id, status, visitor):
    global _last_warning
    body = json.dumps({"event_id": event_id, "status": status, "visitor": visitor}).encode("utf-8")
    req = urllib.request.Request(f"{SERVER_URL}/entrance/event", data=body,
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=1):
            pass
    except OSError as exc:
        if time.time() - _last_warning > 30:          # do not flood the log
            _last_warning = time.time()
            log.warning("Dashboard/Blender server not reachable (%s). Start it: python manage.py serve", exc)


def record_decision(status, visitor, confidence, frame):
    """Store one decision and return its event id."""
    snapshot = None if status == AUTHORIZED else save_snapshot(frame, status)
    event_id = log_event(status, visitor, confidence, snapshot)
    if status == UNRECOGNIZED:
        add_alert("critical", "Unrecognized visitor at the front door", event_id)
    elif status == REVOKED:
        add_alert("warning", f"Revoked person '{visitor}' tried to enter", event_id)
    notify_server(event_id, status, visitor)
    log.info("Decision: %s (%s), match score %.2f, event %s", status, visitor or "unknown", confidence, event_id)
    return event_id
