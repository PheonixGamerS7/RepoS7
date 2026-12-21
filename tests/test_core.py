"""Automated tests for the Python side. Run with:  python manage.py test"""
import functools
import hashlib
import http.server
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "Python"))

import database  # noqa: E402
import face_utils  # noqa: E402
import recognizer  # noqa: E402
import server  # noqa: E402
import train_model  # noqa: E402
import weights  # noqa: E402
from recognizer import Gallery, VisitDecider  # noqa: E402


class TempDatabaseTestCase(unittest.TestCase):
    """Every test gets its own empty database file."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._original_path = database.DB_PATH
        database.DB_PATH = Path(self._tmp.name) / "test.db"
        database.init_db()

    def tearDown(self):
        database.DB_PATH = self._original_path
        self._tmp.cleanup()


class DatabaseTests(TempDatabaseTestCase):
    def test_access_can_be_revoked_and_restored(self):
        database.ensure_visitor("alice")
        self.assertTrue(database.is_authorized("alice"))
        database.set_access("alice", False)
        self.assertFalse(database.is_authorized("alice"))
        database.set_access("alice", True)
        self.assertTrue(database.is_authorized("alice"))

    def test_unknown_person_is_not_authorized(self):
        self.assertFalse(database.is_authorized("nobody"))

    def test_events_alerts_and_counts(self):
        event_id = database.log_event("unrecognized", None, 0.12, "snap.jpg")
        database.add_alert("critical", "test", event_id)
        database.log_event("authorized", "alice", 0.71)
        counts = database.today_counts()
        self.assertEqual(counts["unrecognized"], 1)
        self.assertEqual(counts["authorized"], 1)
        self.assertEqual(database.open_alert_count(), 1)
        alert_id = database.list_alerts()[0]["id"]
        self.assertTrue(database.acknowledge_alert(alert_id))
        self.assertEqual(database.open_alert_count(), 0)
        self.assertEqual(database.last_event()["status"], "authorized")


class DeciderTests(unittest.TestCase):
    def test_two_matching_frames_grant_access(self):
        decider = VisitDecider()
        self.assertIsNone(decider.observe("alice", 0.7, now=0.0))
        status, visitor, score = decider.observe("alice", 0.8, now=0.05)
        self.assertEqual((status, visitor), ("authorized", "alice"))
        self.assertAlmostEqual(score, 0.75)

    def test_three_unknown_frames_deny_access(self):
        decider = VisitDecider()
        self.assertIsNone(decider.observe(None, 0.1, now=0.0))
        self.assertIsNone(decider.observe(None, 0.1, now=0.05))
        status, visitor, _ = decider.observe(None, 0.1, now=0.1)
        self.assertEqual((status, visitor), ("unrecognized", None))

    def test_one_odd_frame_does_not_deny_an_enrolled_person(self):
        decider = VisitDecider()
        outcomes = [decider.observe(n, 0.5, now=i * 0.05) for i, n in enumerate([None, "alice", "alice"])]
        self.assertEqual(outcomes[-1][0], "authorized")

    def test_only_one_decision_per_visit(self):
        decider = VisitDecider()
        decisions = [decider.observe("alice", 0.7, now=i * 0.05) for i in range(10)]
        self.assertEqual(sum(d is not None for d in decisions), 1)

    def test_single_frame_is_noise_not_a_visit(self):
        decider = VisitDecider()
        self.assertIsNone(decider.observe("alice", 0.7, now=0.0))
        self.assertIsNone(decider.end_visit())

    def test_two_different_people_are_never_granted(self):
        decider = VisitDecider()
        decider.observe("alice", 0.6, now=0.0)
        self.assertIsNone(decider.observe("bob", 0.6, now=0.05))        # mixed: wait
        status, _, _ = decider.end_visit()                               # visit ends: deny
        self.assertEqual(status, "unrecognized")

    def test_undecided_for_too_long_is_denied(self):
        decider = VisitDecider()
        decider.observe("alice", 0.6, now=0.0)
        outcome = decider.observe("bob", 0.6, now=3.0)                   # past MAX_DECIDE_SECONDS
        self.assertEqual(outcome[0], "unrecognized")


class ImageQualityTests(unittest.TestCase):
    @staticmethod
    def _face(low, high):
        rng = np.random.default_rng(0)
        return rng.integers(low, high, size=(112, 112, 3), dtype=np.uint8)

    def test_usable_face_passes(self):
        self.assertIsNone(face_utils.quality_problem(self._face(60, 200)))

    def test_dark_face_is_rejected(self):
        self.assertEqual(face_utils.quality_problem(self._face(0, 20)), "Too dark - add light")

    def test_flat_face_is_rejected_as_blurry(self):
        flat = np.full((112, 112, 3), 120, dtype=np.uint8)
        self.assertEqual(face_utils.quality_problem(flat), "Too blurry - hold still")


def _unit(vec):
    vec = np.asarray(vec, dtype=np.float32)
    return vec / np.linalg.norm(vec)


def _cluster(rng, center, n, spread=0.05):
    return np.array([_unit(center + rng.normal(0, spread, center.shape)) for _ in range(n)])


class GalleryAndCalibrationTests(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(3)
        self.centers = [_unit(rng.normal(size=128)) for _ in range(3)]
        self.names = {0: "alice", 1: "bob", 2: "carol"}
        embeddings, labels = [], []
        for pid, center in enumerate(self.centers):
            embeddings.append(_cluster(rng, center, 20))
            labels += [pid] * 20
        self.embeddings = np.vstack(embeddings)
        self.labels = np.array(labels)
        self.rng = rng

    def test_identify_returns_the_right_person(self):
        gallery = Gallery(self.embeddings, self.labels, self.names, threshold=0.4)
        name, score = gallery.identify(_unit(self.centers[1] + self.rng.normal(0, 0.05, 128)))
        self.assertEqual(name, "bob")
        self.assertGreater(score, 0.4)

    def test_a_stranger_is_not_identified(self):
        gallery = Gallery(self.embeddings, self.labels, self.names, threshold=0.4)
        name, score = gallery.identify(_unit(self.rng.normal(size=128)))
        self.assertIsNone(name)
        self.assertLess(score, 0.4)

    def test_calibration_stays_inside_the_limits(self):
        info = train_model.calibrate(self.embeddings, self.labels, self.names)
        low, high = train_model.THRESHOLD_LIMITS
        self.assertTrue(low <= info["threshold"] <= high)
        self.assertGreater(info["genuine_accepted"], 0.95)
        self.assertGreater(info["stranger_rejected"], 0.99)

    def test_calibration_needs_two_people(self):
        one = {0: "alice"}
        self.assertIsNone(train_model.calibrate(self.embeddings[:20], self.labels[:20], one))


class TrainingTests(TempDatabaseTestCase):
    @staticmethod
    def fake_embed(img):
        """Stand-in for the neural network: the average colour, spread over 128 numbers."""
        b, g, r = (float(img[:, :, c].mean()) for c in range(3))
        vec = np.zeros(128, dtype=np.float32)
        vec[0], vec[1], vec[2] = b, g, r
        vec[3:] = 1.0 + np.arange(125) * 0.001
        return vec / np.linalg.norm(vec)

    def _make_people(self, faces_dir, per_person=12):
        rng = np.random.default_rng(1)
        for person, color in (("alice", (200, 40, 40)), ("bob", (40, 200, 40)), ("carol", (40, 40, 200))):
            folder = Path(faces_dir) / person
            folder.mkdir()
            for i in range(per_person):
                img = np.clip(np.array(color) + rng.normal(0, 8, (112, 112, 3)), 0, 255).astype(np.uint8)
                cv2.imwrite(str(folder / f"{i:04d}.png"), img)

    def test_train_saves_a_gallery_that_can_be_loaded(self):
        with tempfile.TemporaryDirectory() as faces_dir, tempfile.TemporaryDirectory() as model_dir:
            self._make_people(faces_dir)
            names, n_photos, info = train_model.train_and_save(
                Path(faces_dir), Path(model_dir), min_images=10, embed=self.fake_embed)
            self.assertEqual(names, ["alice", "bob", "carol"])
            self.assertEqual(n_photos, 36)
            self.assertIsNotNone(info["threshold"])
            self.assertTrue(database.is_authorized("bob"))               # people are registered

            gallery = Gallery.load(Path(model_dir))
            self.assertEqual(gallery.threshold_source, "calibrated")
            sample = cv2.imread(str(Path(faces_dir) / "bob" / "0003.png"))
            self.assertEqual(gallery.identify(self.fake_embed(sample))[0], "bob")

    def test_photos_from_the_old_version_are_skipped(self):
        with tempfile.TemporaryDirectory() as faces_dir:
            folder = Path(faces_dir) / "old"
            folder.mkdir()
            for i in range(15):
                cv2.imwrite(str(folder / f"{i:04d}.png"), np.zeros((200, 200), dtype=np.uint8))   # gray 200x200
            self.assertEqual(train_model.load_dataset(Path(faces_dir), min_images=10), {})

    def test_empty_gallery_is_safe_after_deleting_the_last_person(self):
        with tempfile.TemporaryDirectory() as faces_dir, tempfile.TemporaryDirectory() as model_dir:
            names, count, _ = train_model.train_and_save(
                Path(faces_dir), Path(model_dir), allow_empty=True)
            self.assertEqual((names, count), ([], 0))
            gallery = Gallery.load(Path(model_dir))
            name, score = gallery.identify(np.ones(128, dtype=np.float32) / np.sqrt(128))
            self.assertIsNone(name)
            self.assertEqual(score, -1.0)


class DetectorTests(unittest.TestCase):
    class FakeYuNet:
        def __init__(self, rows):
            self.rows, self.size = rows, None

        def setInputSize(self, size):
            self.size = size

        def detect(self, frame):
            return 1, (np.array(self.rows, dtype=np.float32) if self.rows else None)

    @staticmethod
    def _row(x, w, score):
        return [x, 50, w, w, x + 10, 60, x + 30, 60, x + 20, 80, x + 12, 95, x + 28, 95, score]

    def test_yunet_rows_are_filtered_and_sorted_largest_first(self):
        detector = face_utils.FaceDetector(use_yunet=False)
        detector._yunet = self.FakeYuNet([self._row(10, 90, 0.95), self._row(200, 150, 0.90),
                                          self._row(400, 120, 0.2), self._row(500, 20, 0.99)])
        rows = detector.detect(np.zeros((360, 640, 3), dtype=np.uint8))
        self.assertEqual([int(r[2]) for r in rows], [150, 90])          # weak and tiny faces dropped
        self.assertEqual(detector._yunet.size, (640, 360))

    def test_no_faces_gives_an_empty_list(self):
        detector = face_utils.FaceDetector(use_yunet=False)
        detector._yunet = self.FakeYuNet([])
        self.assertEqual(detector.detect(np.zeros((360, 640, 3), dtype=np.uint8)), [])

    def test_a_failing_yunet_falls_back_to_haar(self):
        detector = face_utils.FaceDetector(use_yunet=False)

        class Broken:
            def setInputSize(self, size):
                raise RuntimeError("boom")

        detector._yunet, detector.kind = Broken(), "yunet"
        self.assertEqual(detector.detect(np.zeros((360, 640, 3), dtype=np.uint8)), [])
        self.assertEqual(detector.kind, "haar")

    def test_haar_row_has_landmarks_inside_the_box(self):
        row = face_utils.haar_row((100, 80, 120, 120))
        self.assertEqual(row.shape, (15,))
        xs, ys = row[4:14:2], row[5:14:2]
        self.assertTrue(all(100 <= x <= 220 for x in xs) and all(80 <= y <= 200 for y in ys))


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class WeightsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        payload = b"pretend this is a neural network" * 1000
        (self.dir / "good.bin").write_bytes(payload)
        self.sha = hashlib.sha256(payload).hexdigest()
        handler = functools.partial(_QuietHandler, directory=str(self.dir))
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self._old = (weights.WEIGHTS_DIR, dict(weights.MODELS["yunet"]))
        weights.WEIGHTS_DIR = self.dir / "weights"
        weights.MODELS["yunet"] = dict(weights.MODELS["yunet"], file="test_model.bin", sha256=self.sha)

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        weights.WEIGHTS_DIR, weights.MODELS["yunet"] = self._old
        self._tmp.cleanup()

    def test_download_tries_the_next_source_and_verifies_the_checksum(self):
        ok = weights.download("yunet", urls=[f"{self.base}/missing.bin", f"{self.base}/good.bin"], show_progress=False)
        self.assertTrue(ok)
        self.assertTrue(weights.is_valid("yunet"))

    def test_a_file_with_the_wrong_checksum_is_rejected(self):
        weights.MODELS["yunet"]["sha256"] = "0" * 64
        ok = weights.download("yunet", urls=[f"{self.base}/good.bin"], show_progress=False)
        self.assertFalse(ok)
        self.assertFalse(weights.path_of("yunet").exists())

    def test_damaged_file_is_not_valid(self):
        weights.WEIGHTS_DIR.mkdir(parents=True, exist_ok=True)
        weights.path_of("yunet").write_bytes(b"damaged")
        self.assertFalse(weights.is_valid("yunet"))


class FakeCapture:
    """A camera that makes a new numbered frame every time it is read."""

    def __init__(self):
        self.n = 0

    def isOpened(self):
        return True

    def read(self):
        import time
        time.sleep(0.005)
        self.n += 1
        return True, np.full((4, 4, 3), self.n % 255, dtype=np.uint8)

    def release(self):
        pass


class CameraTests(unittest.TestCase):
    def test_always_returns_a_newer_frame(self):
        camera = face_utils.LatestFrameCamera(opener=FakeCapture)
        try:
            frame, count = camera.read(0)
            self.assertIsNotNone(frame)
            newer, newer_count = camera.read(count)
            self.assertNotEqual(newer_count, count)
        finally:
            camera.release()

    def test_a_missing_camera_gives_a_clear_error(self):
        class Dead(FakeCapture):
            def isOpened(self):
                return False

        with self.assertRaises(RuntimeError):
            face_utils.LatestFrameCamera(opener=Dead)


@unittest.skipUnless(weights.is_valid("sface"), "run 'python manage.py get-models' to enable this test")
class RealModelTests(unittest.TestCase):
    def test_fingerprint_is_128_unit_numbers_and_identical_faces_match(self):
        embedder = recognizer.Embedder()
        face = np.random.default_rng(5).integers(0, 255, (112, 112, 3), dtype=np.uint8)
        first, second = embedder.embed(face), embedder.embed(face.copy())
        self.assertEqual(first.shape, (128,))
        self.assertAlmostEqual(float(np.linalg.norm(first)), 1.0, places=4)
        self.assertAlmostEqual(float(first @ second), 1.0, places=4)


class ServerTests(TempDatabaseTestCase):
    def setUp(self):
        super().setUp()
        server.app.config["TESTING"] = True
        self.client = server.app.test_client()
        server._frame.update(jpeg=None, ts=0.0)
        server._state.update(event_id=0, status=None, visitor=None, ts=0.0)
        server._enrollment.update(status="idle", name=None, message="")
        server._detection_heartbeat = server.time.time()
        server._login_failures.clear()
        database.create_admin("test-admin", generate_password_hash(
            "Testing-Password-123!", method="pbkdf2:sha256:1000"))
        with self.client.session_transaction() as browser_session:
            browser_session["admin_username"] = "test-admin"
            browser_session["csrf_token"] = "test-csrf-token"

    @property
    def csrf(self):
        return {"X-CSRF-Token": "test-csrf-token"}

    def test_bridge_event_then_state(self):
        r = self.client.post("/entrance/event", json={"event_id": 7, "status": "authorized", "visitor": "alice"})
        self.assertEqual(r.status_code, 200)
        state = self.client.get("/entrance/state").get_json()
        self.assertEqual((state["event_id"], state["status"], state["visitor"]), (7, "authorized", "alice"))

    def test_invalid_status_is_rejected(self):
        r = self.client.post("/entrance/event", json={"status": "hacked"})
        self.assertEqual(r.status_code, 400)

    def test_live_frame_round_trip(self):
        self.assertEqual(self.client.get("/live.jpg").status_code, 404)
        self.client.post("/entrance/frame", data=b"\xff\xd8\xff fake jpeg", content_type="image/jpeg")
        r = self.client.get("/live.jpg")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.mimetype, "image/jpeg")

    def test_dashboard_api(self):
        database.log_event("unrecognized", None, 0.12, "x.jpg")
        status = self.client.get("/api/status").get_json()
        self.assertEqual(status["today"]["unrecognized"], 1)
        events = self.client.get("/api/events?limit=5").get_json()
        self.assertEqual(events[0]["status"], "unrecognized")
        self.assertEqual(self.client.get("/api/events?status=bogus").status_code, 400)
        csv_data = self.client.get("/api/events.csv").data
        self.assertIn(b"unrecognized", csv_data)
        self.assertIn(b"score", csv_data)

    def test_grant_and_revoke_from_dashboard(self):
        database.ensure_visitor("alice")
        r = self.client.post("/api/visitors/alice/access", json={"authorized": False}, headers=self.csrf)
        self.assertEqual(r.status_code, 200)
        self.assertFalse(database.is_authorized("alice"))
        bad = self.client.post("/api/visitors/alice/access", json={"authorized": "yes"}, headers=self.csrf)
        self.assertEqual(bad.status_code, 400)
        missing = self.client.post("/api/visitors/nobody/access", json={"authorized": True}, headers=self.csrf)
        self.assertEqual(missing.status_code, 404)

    def test_delete_visitor_removes_database_entry_and_face_files(self):
        database.ensure_visitor("bob")
        with tempfile.TemporaryDirectory() as face_dir:
            folder = Path(face_dir) / "bob"
            folder.mkdir()
            (folder / "0001.png").write_bytes(b"test")
            with patch.object(server, "FACE_DATA_DIR", Path(face_dir)), \
                    patch("train_model.train_and_save", return_value=([], 0, {})):
                response = self.client.delete("/api/visitors/bob", headers=self.csrf)
            self.assertEqual(response.status_code, 200)
            self.assertFalse(database.is_authorized("bob"))
            self.assertFalse(folder.exists())

    def test_dashboard_api_requires_admin_login_and_csrf(self):
        anonymous = server.app.test_client()
        self.assertEqual(anonymous.get("/api/status").status_code, 401)
        self.assertEqual(anonymous.get("/dashboard").status_code, 302)
        bad_csrf = self.client.post("/api/visitors/alice/access", json={"authorized": False})
        self.assertEqual(bad_csrf.status_code, 400)

    def test_api_is_unavailable_until_first_admin_is_created(self):
        with database.connect() as conn:
            conn.execute("DELETE FROM admins")
        anonymous = server.app.test_client()
        self.assertEqual(anonymous.get("/api/status").status_code, 503)
        self.assertEqual(anonymous.get("/dashboard").status_code, 302)

    def test_admin_login_uses_password_hash_and_setup_is_single_admin(self):
        anonymous = server.app.test_client()
        page = anonymous.get("/login")
        self.assertEqual(page.status_code, 200)
        with anonymous.session_transaction() as browser_session:
            csrf_token = browser_session["csrf_token"]
        response = anonymous.post("/login", data={
            "username": "test-admin", "password": "Testing-Password-123!", "csrf_token": csrf_token,
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(anonymous.get("/api/status").status_code, 200)

        with database.connect() as conn:
            conn.execute("DELETE FROM admins")
        setup_browser = server.app.test_client()
        page = setup_browser.get("/setup")
        self.assertEqual(page.status_code, 200)
        with setup_browser.session_transaction() as browser_session:
            csrf_token = browser_session["csrf_token"]
        created = setup_browser.post("/setup", data={
            "username": "sole-admin", "password": "A-Long-Unique-Password!",
            "csrf_token": csrf_token,
        })
        self.assertEqual(created.status_code, 302)
        with database.connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM admins").fetchone()[0], 1)

    def test_dashboard_can_queue_and_complete_new_authorization(self):
        queued = self.client.post("/api/enrollment", json={"name": "new_person"}, headers=self.csrf)
        self.assertEqual(queued.status_code, 202)
        claim = self.client.get("/entrance/enrollment/claim").get_json()
        self.assertEqual(claim["name"], "new_person")
        status = self.client.get("/api/enrollment").get_json()
        self.assertEqual(status["status"], "running")
        result = self.client.post("/entrance/enrollment/result",
                                  json={"status": "completed", "message": "Person authorized."})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(self.client.get("/api/enrollment").get_json()["status"], "completed")

    def test_enrollment_rejects_invalid_or_duplicate_names(self):
        invalid = self.client.post("/api/enrollment", json={"name": "../bad"}, headers=self.csrf)
        self.assertEqual(invalid.status_code, 400)
        database.ensure_visitor("alice")
        duplicate = self.client.post("/api/enrollment", json={"name": "Alice"}, headers=self.csrf)
        self.assertEqual(duplicate.status_code, 409)

    def test_enrollment_requires_active_detection(self):
        server._detection_heartbeat = 0.0
        response = self.client.post("/api/enrollment", json={"name": "new_person"}, headers=self.csrf)
        self.assertEqual(response.status_code, 503)

    def test_alert_acknowledge(self):
        database.add_alert("critical", "x")
        alert_id = database.list_alerts()[0]["id"]
        self.assertEqual(self.client.post(f"/api/alerts/{alert_id}/ack", headers=self.csrf).status_code, 200)
        self.assertEqual(self.client.get("/api/alerts?open=1").get_json(), [])

    def test_dashboard_page_renders(self):
        r = self.client.get("/dashboard")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"SMART SECURITY", r.data)
        self.assertIn(b"YuNet + SFace", r.data)


if __name__ == "__main__":
    unittest.main()
