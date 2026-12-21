"""Sends test visitor events through the same pipeline as the camera. No webcam needed."""
import random
import time

import cv2
import numpy as np

from database import AUTHORIZED, UNRECOGNIZED, init_db, list_visitors
from events import record_decision


def _placeholder(line):
    img = np.full((480, 640, 3), (40, 40, 40), dtype=np.uint8)
    cv2.putText(img, "SIMULATED VISIT", (150, 200), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 255, 255), 2)
    cv2.putText(img, line, (150, 260), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
    return img


def run(gap=12.0):
    init_db()
    people = [v["name"] for v in list_visitors() if v["authorized"]]
    if people:
        script = [(AUTHORIZED, people[0]), (UNRECOGNIZED, None), (AUTHORIZED, people[0])]
    else:
        print("No authorized people enrolled yet, so this sends two unknown visitors.")
        script = [(UNRECOGNIZED, None), (UNRECOGNIZED, None)]

    for i, (status, name) in enumerate(script, 1):
        score = random.uniform(0.60, 0.85) if status == AUTHORIZED else random.uniform(0.05, 0.25)
        event_id = record_decision(status, name, score, _placeholder(f"{status} {name or ''}".strip()))
        label = f"{status} {name}" if name else status
        print(f"[{i}/{len(script)}] sent {label} (event {event_id})")
        if i < len(script):
            time.sleep(gap)
    print("Done. Dashboard: http://127.0.0.1:5000/dashboard")
    return 0
