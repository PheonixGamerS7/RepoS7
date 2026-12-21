"""Face fingerprints (SFace), the enrolled gallery, and the logic that turns frames into one decision."""
import json
from collections import Counter, deque

import cv2
import numpy as np

import weights
from config import (DEFAULT_THRESHOLD, MAX_DECIDE_SECONDS, MODEL_DIR, TOP_K,
                    USE_CALIBRATED_THRESHOLD, VOTE_DENY, VOTE_GRANT, VOTE_WINDOW)
from database import AUTHORIZED, UNRECOGNIZED


class Embedder:
    """Aligns a face and turns it into a 128-number fingerprint (unit length)."""

    def __init__(self):
        if not weights.is_valid("sface"):
            raise FileNotFoundError("The face-recognition model is missing. Run: python manage.py get-models")
        self.net = cv2.FaceRecognizerSF.create(str(weights.path_of("sface")), "")

    def align(self, frame, row):
        """Cut out the face and rotate it so the eyes are level. Returns a 112x112 BGR image."""
        return self.net.alignCrop(frame, row)

    def embed(self, aligned):
        feature = np.asarray(self.net.feature(aligned), dtype=np.float32).reshape(-1)
        return feature / (np.linalg.norm(feature) + 1e-9)


def person_score(similarities):
    """A person's score: the average of their best TOP_K matching photos (resists one odd photo)."""
    k = min(TOP_K, len(similarities))
    return float(np.sort(similarities)[-k:].mean())


def load_threshold(model_dir=MODEL_DIR):
    """Return (threshold, source) where source is 'calibrated' or 'default'."""
    path = model_dir / "calibration.json"
    if USE_CALIBRATED_THRESHOLD and path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("threshold") is not None:
            return float(data["threshold"]), "calibrated"
    return DEFAULT_THRESHOLD, "default"


class Gallery:
    """The fingerprints of every enrolled person, and the matching rule."""

    def __init__(self, embeddings, labels, names, threshold, source="default"):
        self.embeddings = np.asarray(embeddings, dtype=np.float32)
        self.labels = np.asarray(labels)
        self.names = dict(names)                          # {id: name}
        self.threshold = float(threshold)
        self.threshold_source = source
        self._index = {pid: np.where(self.labels == pid)[0] for pid in self.names}

    @classmethod
    def load(cls, model_dir=MODEL_DIR):
        gallery_file, labels_file = model_dir / "gallery.npz", model_dir / "labels.json"
        if not (gallery_file.exists() and labels_file.exists()):
            raise FileNotFoundError("No trained model found. Run: python manage.py train")
        data = np.load(gallery_file)
        names = {int(k): v for k, v in json.loads(labels_file.read_text(encoding="utf-8")).items()}
        threshold, source = load_threshold(model_dir)
        return cls(data["embeddings"], data["labels"], names, threshold, source)

    def identify(self, embedding):
        """Returns (name or None, best score). A higher score is a closer match."""
        sims = self.embeddings @ embedding
        best_name, best_score = None, -1.0
        for pid, name in self.names.items():
            score = person_score(sims[self._index[pid]])
            if score > best_score:
                best_name, best_score = name, score
        if best_score >= self.threshold:
            return best_name, best_score
        return None, best_score


class VisitDecider:
    """Turns several per-frame results into ONE decision per visit.

    observe(name, score, now) -> (status, visitor, score) once decided, else None
    end_visit()               -> a final decision if one is still owed, else None
    """

    def __init__(self):
        self.reset()

    def reset(self):
        self.votes = deque(maxlen=VOTE_WINDOW)
        self.started = None
        self.decided = False
        self.seen = 0

    def observe(self, name, score, now):
        if self.decided:
            return None
        if self.started is None:
            self.started = now
        self.votes.append((name, score))
        self.seen += 1

        counts = Counter(n for n, _ in self.votes)
        people = [n for n in counts if n is not None]
        if len(people) == 1 and counts[people[0]] >= VOTE_GRANT:
            return self._finish(people[0])
        if counts.get(None, 0) >= VOTE_DENY:
            return self._finish(None)
        if now - self.started >= MAX_DECIDE_SECONDS and self.seen >= VOTE_GRANT:
            return self._finish(None)            # not sure in time (or two people mixed up): deny
        return None

    def end_visit(self):
        result = None
        if not self.decided and self.seen >= VOTE_GRANT:
            result = self._finish(None)          # the visit ended without agreement: deny
        self.reset()
        return result

    def _finish(self, winner):
        self.decided = True
        scores = [s for n, s in self.votes if n == winner] or [s for _, s in self.votes]
        score = float(np.mean(scores))
        if winner is None:
            return UNRECOGNIZED, None, score
        return AUTHORIZED, winner, score
