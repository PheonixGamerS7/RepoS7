"""Tests for the Blender controller's logic. They run without Blender: bpy is optional."""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("door_controller", ROOT / "Blender" / "door_controller.py")
dc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dc)


class PoseTests(unittest.TestCase):
    def test_idle_without_an_event(self):
        self.assertEqual(dc.pose_at(None, 0.0), dc.IDLE)
        self.assertEqual(dc.pose_at("authorized", dc.EVENT_END + 1), dc.IDLE)

    def test_authorized_visitor_opens_then_closes_the_door(self):
        self.assertEqual(dc.door_angle("authorized", 0.5), 0.0)
        self.assertGreater(dc.door_angle("authorized", dc.DOOR_OPEN_AT + 0.6), 0.0)
        self.assertAlmostEqual(dc.door_angle("authorized", dc.DOOR_OPEN_AT + dc.DOOR_MOVE + 0.5), dc.OPEN_ANGLE)
        self.assertAlmostEqual(dc.door_angle("authorized", dc.DOOR_CLOSE_AT + dc.DOOR_MOVE + 0.1), 0.0)

    def test_denied_visitors_never_open_the_door(self):
        for t in (0.0, 2.5, 3.0, 5.0, 8.0):
            self.assertEqual(dc.pose_at("unrecognized", t).door_angle, 0.0)
            self.assertEqual(dc.pose_at("revoked", t).door_angle, 0.0)

    def test_light_colours(self):
        self.assertEqual(dc.pose_at("authorized", 3.0).light_rgb, dc.GREEN)
        self.assertEqual(dc.pose_at("unrecognized", 3.0).light_rgb, dc.RED)
        self.assertEqual(dc.pose_at("revoked", 3.0).light_rgb, dc.AMBER)

    def test_visitor_walks_from_street_to_door(self):
        self.assertEqual(dc.visitor_position("authorized", 0.0), dc.STREET)
        self.assertEqual(dc.visitor_position("authorized", dc.WALK_TIME), dc.FRONT)

    def test_visitor_leaves_the_view(self):
        self.assertIsNone(dc.visitor_position("authorized", dc.ENTER_AT + dc.ENTER_TIME + 0.1))
        self.assertIsNone(dc.visitor_position("unrecognized", dc.LEAVE_AT + dc.LEAVE_TIME + 0.1))

    def test_sign_text(self):
        self.assertEqual(dc.pose_at("authorized", 3.0, "Ana").text, "WELCOME Ana")
        self.assertEqual(dc.pose_at("unrecognized", 3.0).text, "ACCESS DENIED")
        self.assertEqual(dc.pose_at("authorized", 1.0).text, "CHECKING...")


class FakeRig:
    def __init__(self):
        self.poses = []

    def apply(self, pose):
        self.poses.append(pose)

    @property
    def last(self):
        return self.poses[-1]


class LiveControllerTests(unittest.TestCase):
    BASE = 1000.0

    def setUp(self):
        self.rig = FakeRig()
        self.ctrl = dc.LiveController(self.rig)
        self.state = {"event_id": 5, "status": "authorized", "visitor": "old", "ts": self.BASE - 60}
        self._original_fetch = dc.fetch_state
        dc.fetch_state = lambda: dict(self.state) if self.state is not None else None

    def tearDown(self):
        dc.fetch_state = self._original_fetch

    def test_old_event_present_at_startup_is_not_replayed(self):
        self.ctrl.tick(now=self.BASE)
        self.assertEqual(self.rig.last, dc.IDLE)

    def test_new_event_starts_the_scene(self):
        self.ctrl.tick(now=self.BASE)                              # first contact, event 5
        self.state = {"event_id": 6, "status": "unrecognized", "visitor": None, "ts": self.BASE + 1}
        self.ctrl.tick(now=self.BASE + 1.1)
        self.assertEqual(self.rig.last.text, "CHECKING...")
        self.ctrl.tick(now=self.BASE + 1 + dc.DECISION_TIME + 0.5)
        self.assertEqual(self.rig.last.text, "ACCESS DENIED")
        self.ctrl.tick(now=self.BASE + 1 + dc.EVENT_END + 0.5)
        self.assertEqual(self.rig.last, dc.IDLE)

    def test_stale_event_is_ignored(self):
        self.ctrl.tick(now=self.BASE)
        self.state = {"event_id": 7, "status": "authorized", "visitor": "x", "ts": self.BASE - 30}
        self.ctrl.tick(now=self.BASE + 1)
        self.assertEqual(self.rig.last, dc.IDLE)

    def test_door_never_jumps_when_the_event_changes(self):
        """An open door closes smoothly when a denied visit starts, instead of snapping shut."""
        self.ctrl.tick(now=self.BASE)                           # learn the current event
        self.state = {"event_id": 8, "status": "authorized", "visitor": "Ana", "ts": self.BASE}
        angles, t = [], self.BASE
        for _ in range(110):                                    # 5.5 s: the door opens fully
            t += 0.05
            self.ctrl.tick(now=t)
            angles.append(self.rig.last.door_angle)
        self.assertAlmostEqual(angles[-1], dc.OPEN_ANGLE)
        self.state = {"event_id": 9, "status": "unrecognized", "visitor": None, "ts": t}
        for _ in range(30):
            t += 0.05
            self.ctrl.tick(now=t)
            angles.append(self.rig.last.door_angle)
        steps = [abs(b - a) for a, b in zip(angles, angles[1:])]
        self.assertLessEqual(max(steps), dc.LiveController.DOOR_SPEED * 0.05 + 1e-9)
        self.assertAlmostEqual(angles[-1], 0.0)

    def test_offline_server_shows_offline(self):
        self.ctrl.tick(now=self.BASE)
        self.state = None
        self.ctrl.tick(now=self.BASE + 1)
        self.assertEqual(self.rig.last.text, "OFFLINE")


if __name__ == "__main__":
    unittest.main()
