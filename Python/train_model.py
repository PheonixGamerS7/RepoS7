"""Builds the face gallery from the enrolled photos and calibrates the recognition threshold.

Run after enrolling people:  python manage.py train   (takes a few seconds)
"""
import json
from pathlib import Path

import cv2
import numpy as np

from config import FACE_DATA_DIR, MODEL_DIR, THRESHOLD_LIMITS
from database import ensure_visitor, init_db
from face_utils import ALIGNED_SIZE
from logger import get_logger
from recognizer import Embedder, person_score

log = get_logger("train", "train.log")
MIN_IMAGES = 10
STRANGER_MARGIN = 0.10          # the threshold sits this far above the most similar stranger


def load_dataset(face_dir=FACE_DATA_DIR, min_images=MIN_IMAGES):
    """Return {name: [aligned 112x112 BGR images]} for each person with enough usable photos."""
    dataset = {}
    for person_dir in sorted(p for p in Path(face_dir).iterdir() if p.is_dir()):
        images, skipped = [], 0
        for path in sorted(person_dir.glob("*.png")):
            img = cv2.imread(str(path), cv2.IMREAD_COLOR)
            if img is not None and img.shape == (ALIGNED_SIZE, ALIGNED_SIZE, 3):
                images.append(img)
            else:
                skipped += 1
        if skipped:
            log.warning("'%s': %d photos from the old version were skipped. "
                        "Re-enroll with: python manage.py enroll %s --reset", person_dir.name, skipped, person_dir.name)
        if len(images) >= min_images:
            dataset[person_dir.name] = images
        else:
            log.warning("Skipping '%s': %d usable photos (need at least %d).", person_dir.name, len(images), min_images)
    return dataset


def calibrate(embeddings, labels, names):
    """Choose the threshold from two kinds of scores.

    Genuine:  each photo against the person's OTHER photos.
    Stranger: each photo of one person against everyone else's gallery.

    The threshold is the official SFace value (0.363), or higher when strangers look similar,
    and is kept between the limits in config.py. Returns None when fewer than two people are enrolled.
    """
    ids = sorted(names)
    if len(ids) < 2:
        return None
    genuine, stranger = [], []
    for pid in ids:
        mine = np.where(labels == pid)[0]
        for i in mine:
            others = mine[mine != i]
            if len(others):
                genuine.append(person_score(embeddings[others] @ embeddings[i]))
        for qid in ids:
            if qid == pid:
                continue
            for j in np.where(labels == qid)[0]:
                stranger.append(person_score(embeddings[mine] @ embeddings[j]))

    low, high = THRESHOLD_LIMITS
    genuine_p5 = float(np.percentile(genuine, 5))
    stranger_p99 = float(np.percentile(stranger, 99))
    threshold = float(np.clip(stranger_p99 + STRANGER_MARGIN, low, high))
    if genuine_p5 > threshold + 0.1:
        note = "Good separation: enrolled people score well above strangers."
    else:
        note = ("Enrolled people and strangers score close together. Improve the lighting and "
                "enroll again, or enrolled people may sometimes be asked to retry.")
    return {
        "threshold": round(threshold, 3),
        "genuine_p5": round(genuine_p5, 3),
        "genuine_median": round(float(np.median(genuine)), 3),
        "stranger_p99": round(stranger_p99, 3),
        "stranger_median": round(float(np.median(stranger)), 3),
        "genuine_accepted": round(float(np.mean(np.array(genuine) >= threshold)), 3),
        "stranger_rejected": round(float(np.mean(np.array(stranger) < threshold)), 3),
        "note": note,
    }


def train_and_save(face_dir=FACE_DATA_DIR, model_dir=MODEL_DIR, min_images=MIN_IMAGES, embed=None,
                   allow_empty=False):
    """Compute every photo's fingerprint and save the gallery. `embed` can be replaced in tests."""
    dataset = load_dataset(face_dir, min_images)
    if not dataset:
        if allow_empty:
            model_dir.mkdir(parents=True, exist_ok=True)
            np.savez(model_dir / "gallery.npz",
                     embeddings=np.empty((0, 128), dtype=np.float32),
                     labels=np.empty((0,), dtype=np.int32))
            (model_dir / "labels.json").write_text("{}", encoding="utf-8")
            (model_dir / "calibration.json").write_text(
                json.dumps({"threshold": None, "note": "No enrolled people."}, indent=2),
                encoding="utf-8")
            return [], 0, {"threshold": None, "note": "No enrolled people."}
        raise SystemExit("No people with enough usable photos. Enroll at least one person first.")
    init_db()
    embed = embed or Embedder().embed
    names = list(dataset)
    vectors, labels = [], []
    for pid, name in enumerate(names):
        for img in dataset[name]:
            vectors.append(embed(img))
            labels.append(pid)
    embeddings = np.asarray(vectors, dtype=np.float32)
    labels = np.asarray(labels, dtype=np.int32)
    info = calibrate(embeddings, labels, dict(enumerate(names))) or {
        "threshold": None,
        "note": "Only one person enrolled, so the default threshold is used. "
                "Enroll a second person to calibrate automatically.",
    }

    model_dir.mkdir(parents=True, exist_ok=True)
    np.savez(model_dir / "gallery.npz", embeddings=embeddings, labels=labels)
    (model_dir / "labels.json").write_text(
        json.dumps({str(i): n for i, n in enumerate(names)}, indent=2), encoding="utf-8")
    (model_dir / "calibration.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    for name in names:
        ensure_visitor(name)
    log.info("Trained %d photos for %d people: %s", len(labels), len(names), ", ".join(names))
    return names, len(labels), info


def main():
    names, n_photos, info = train_and_save()
    print(f"Trained on {n_photos} photos for {len(names)} people: {', '.join(names)}")
    if info.get("threshold") is not None:
        print(f"Calibrated threshold: {info['threshold']}  "
              f"(enrolled people score about {info['genuine_median']}, strangers about {info['stranger_median']})")
        print(f"On your photos: {info['genuine_accepted'] * 100:.0f}% of enrolled photos accepted, "
              f"{info['stranger_rejected'] * 100:.0f}% of stranger photos rejected")
    print(info["note"])
    print("Model saved in Python/model. Next: python manage.py detect")
    return 0
