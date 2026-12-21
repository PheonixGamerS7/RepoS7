# Blender/door_controller.py
# Drives the door, the status light, the sign and the visitor in the Blender house. Blender 5.3.
#
# Run it in the Text Editor (Run Script) AFTER build_house.py, and after you open the .blend.
#
#   MODE = "live"  Reacts to real visitors from the Python system.
#                  Start first:  python manage.py serve   and   python manage.py detect
#                  (or  python manage.py simulate  to send test visitors without a camera)
#   MODE = "demo"  Plays a built-in scenario on the timeline: press Space.
#                  An authorized visitor (door opens and closes), then a denied visitor (door stays shut).
#
# Running the script again replaces the previous controller, so timers never stack up.
import json
import math
import time
import urllib.request
from collections import namedtuple

try:
    import bpy
except ImportError:          # the pure logic below can also be tested outside Blender
    bpy = None

MODE = "live"                # "live" or "demo"
SERVER_URL = "http://127.0.0.1:5000/entrance/state"

FPS = 24
FETCH_EVERY = 0.25           # seconds between requests to the server
TICK = 0.05                  # Blender timer interval in seconds
MAX_EVENT_AGE = 3.0          # live: ignore events older than this (e.g. when Blender starts)

# Timeline of one visitor event, in seconds after the event starts
WALK_TIME = 1.5              # visitor walks from the street to the door
DECISION_TIME = 2.5          # scan finished: light and sign change
DOOR_MOVE = 1.2              # time for the door to swing open or shut
DOOR_HOLD = 2.5              # how long an authorized door stays open
DOOR_OPEN_AT = DECISION_TIME
DOOR_CLOSE_AT = DOOR_OPEN_AT + DOOR_MOVE + DOOR_HOLD
ENTER_AT = DOOR_OPEN_AT + DOOR_MOVE
ENTER_TIME = 1.5
LEAVE_AT = DECISION_TIME + 1.5
LEAVE_TIME = 1.5
EVENT_END = DECISION_TIME + 8.0    # light and sign return to SECURE after this

OPEN_ANGLE = math.radians(90)
STREET = (0.0, -8.0)
FRONT = (0.0, -4.6)            # where the visitor stands at the door
INSIDE = (0.0, -2.2)

GREEN = (0.0, 1.0, 0.1)
RED = (1.0, 0.0, 0.0)
AMBER = (1.0, 0.45, 0.0)
OFF = (0.0, 0.0, 0.0)
WHITE = (0.9, 0.9, 0.9)

EVENTS = ("authorized", "unrecognized", "revoked")
Pose = namedtuple("Pose", "door_angle visitor light_rgb light_strength text")
IDLE = Pose(0.0, None, OFF, 0.0, "SECURE")

# Demo timeline: (start second, status, name)
DEMO_SCRIPT = [(1.0, "authorized", "Resident"), (16.0, "unrecognized", None)]


def ease(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def _lerp(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def visitor_position(status, age):
    """Ground position (x, y) of the visitor, or None when the visitor is not in view."""
    if age < WALK_TIME:
        return _lerp(STREET, FRONT, ease(age / WALK_TIME))
    if status == "authorized":
        if age < ENTER_AT:
            return FRONT
        if age < ENTER_AT + ENTER_TIME:
            return _lerp(FRONT, INSIDE, ease((age - ENTER_AT) / ENTER_TIME))
        return None                                   # went inside the house
    if age < LEAVE_AT:
        return FRONT
    if age < LEAVE_AT + LEAVE_TIME:
        return _lerp(FRONT, STREET, ease((age - LEAVE_AT) / LEAVE_TIME))
    return None                                       # walked away


def door_angle(status, age):
    """Door rotation in radians. Only an authorized visitor opens the door."""
    if status != "authorized":
        return 0.0
    if age < DOOR_OPEN_AT:
        return 0.0
    if age < DOOR_OPEN_AT + DOOR_MOVE:
        return OPEN_ANGLE * ease((age - DOOR_OPEN_AT) / DOOR_MOVE)
    if age < DOOR_CLOSE_AT:
        return OPEN_ANGLE
    if age < DOOR_CLOSE_AT + DOOR_MOVE:
        return OPEN_ANGLE * (1.0 - ease((age - DOOR_CLOSE_AT) / DOOR_MOVE))
    return 0.0


def pose_at(status, age, name=None):
    """Pure function: how the scene should look `age` seconds after an event of this status."""
    if status not in EVENTS or age < 0 or age >= EVENT_END:
        return IDLE
    visitor = visitor_position(status, age)
    if age < DECISION_TIME:
        return Pose(0.0, visitor, OFF, 0.0, "CHECKING...")
    blink_on = int(age * 2) % 2 == 0                  # denied states flash twice a second
    if status == "authorized":
        text = f"WELCOME {name}" if name else "ACCESS GRANTED"
        return Pose(door_angle(status, age), visitor, GREEN, 8.0, text)
    if status == "revoked":
        return Pose(0.0, visitor, AMBER, 8.0 if blink_on else 1.0, "ACCESS REVOKED")
    return Pose(0.0, visitor, RED, 8.0 if blink_on else 1.0, "ACCESS DENIED")


def fetch_state():
    try:
        with urllib.request.urlopen(SERVER_URL, timeout=0.2) as resp:
            return json.load(resp)
    except Exception:
        return None


class LiveController:
    """Turns server state into poses. The rig argument is anything with an apply(pose) method."""

    DOOR_SPEED = math.radians(120)     # the door never swings faster than this, so changes look smooth

    def __init__(self, rig):
        self.rig = rig
        self.last_fetch = 0.0
        self.known_event = None
        self.event = None              # (status, visitor, started_at)
        self.online = True
        self.door_angle = 0.0          # the angle shown; it moves toward the target angle
        self.last_tick = None

    def tick(self, now=None):
        now = time.time() if now is None else now
        if now - self.last_fetch >= FETCH_EVERY:
            self.last_fetch = now
            state = fetch_state()
            self.online = state is not None
            if state is not None:
                self._accept(state, now)
        dt = 0.0 if self.last_tick is None else min(0.5, max(0.0, now - self.last_tick))
        self.last_tick = now
        pose = self._current_pose(now)
        step = self.DOOR_SPEED * dt
        self.door_angle += max(-step, min(step, pose.door_angle - self.door_angle))
        self.rig.apply(pose._replace(door_angle=self.door_angle))
        return TICK

    def _current_pose(self, now):
        if not self.online:
            return IDLE._replace(text="OFFLINE")
        if self.event is not None and now - self.event[2] < EVENT_END:
            status, visitor, started = self.event
            return pose_at(status, now - started, visitor)
        self.event = None
        return IDLE

    def _accept(self, state, now):
        event_id = state.get("event_id")
        if self.known_event is None:       # first contact: do not replay an old event
            self.known_event = event_id
            return
        if event_id == self.known_event:
            return
        self.known_event = event_id
        started = float(state.get("ts") or 0.0)
        if state.get("status") in EVENTS and now - started <= MAX_EVENT_AGE:
            self.event = (state["status"], state.get("visitor"), started)


if bpy is not None:
    TIMER_KEY = "hsm_live_timer"
    HANDLER_NAME = "hsm_demo_frame_handler"
    RIG = None
    LIVE = None

    def _find(kind, name):
        table = bpy.data.objects if kind == "object" else bpy.data.materials
        item = table.get(name)
        if item is None:
            raise RuntimeError(f"'{name}' not found. Run build_house.py first.")
        return item

    class HouseRig:
        """Applies a Pose to the objects that build_house.py creates."""

        def __init__(self):
            self.door = _find("object", "EntranceDoor")
            self.visitor = _find("object", "Visitor")
            self.sign = _find("object", "StatusText")
            self.light = _find("material", "StatusMaterial").node_tree.nodes["Principled BSDF"]
            self.sign_glow = _find("material", "TextMaterial").node_tree.nodes["Principled BSDF"]
            self._sign_text = None
            self._visitor_visible = None

        def apply(self, pose):
            self.door.rotation_euler.z = pose.door_angle
            visible = pose.visitor is not None
            if visible:
                self.visitor.location = (pose.visitor[0], pose.visitor[1], 0.0)
            if visible != self._visitor_visible:
                self.visitor.hide_viewport = not visible
                self.visitor.hide_render = not visible
                self._visitor_visible = visible
            self.light.inputs["Emission Color"].default_value = (*pose.light_rgb, 1.0)
            self.light.inputs["Emission Strength"].default_value = pose.light_strength
            sign_rgb = pose.light_rgb if pose.light_strength > 0 else WHITE
            self.sign_glow.inputs["Emission Color"].default_value = (*sign_rgb, 1.0)
            self.sign_glow.inputs["Emission Strength"].default_value = 3.0
            if pose.text != self._sign_text:
                self.sign.data.body = pose.text
                self._sign_text = pose.text

    def _live_tick():
        try:
            return LIVE.tick()
        except Exception as exc:          # keep Blender responsive if something goes wrong
            print("HSM door controller:", exc)
            return 1.0

    def _demo_pose(scene):
        t = (scene.frame_current - scene.frame_start) / FPS
        current = None
        for start, status, name in DEMO_SCRIPT:
            if t >= start:
                current = (start, status, name)
        if current is None:
            return IDLE
        start, status, name = current
        return pose_at(status, t - start, name)

    @bpy.app.handlers.persistent
    def hsm_demo_frame_handler(scene, *args):
        if RIG is not None:
            RIG.apply(_demo_pose(scene))

    def _stop_previous():
        old_timer = bpy.app.driver_namespace.pop(TIMER_KEY, None)
        if old_timer is not None and bpy.app.timers.is_registered(old_timer):
            bpy.app.timers.unregister(old_timer)
        for handler in list(bpy.app.handlers.frame_change_post):
            if getattr(handler, "__name__", "") == HANDLER_NAME:
                bpy.app.handlers.frame_change_post.remove(handler)

    def start(mode):
        global RIG, LIVE
        _stop_previous()
        RIG = HouseRig()
        if mode == "live":
            LIVE = LiveController(RIG)
            bpy.app.driver_namespace[TIMER_KEY] = _live_tick
            bpy.app.timers.register(_live_tick, first_interval=0.1, persistent=True)
            print(f"HSM door controller: LIVE mode, reading {SERVER_URL}")
        elif mode == "demo":
            bpy.app.handlers.frame_change_post.append(hsm_demo_frame_handler)
            hsm_demo_frame_handler(bpy.context.scene)
            print("HSM door controller: DEMO mode. Press Space to play the timeline.")
        else:
            raise ValueError("MODE must be 'live' or 'demo'")

    start(MODE)
