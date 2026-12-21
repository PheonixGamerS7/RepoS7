"""Flask server: Blender bridge, live camera frame, dashboard page and dashboard API."""
import csv
import io
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import sqlite3
from datetime import timedelta

from flask import (Flask, Response, abort, jsonify, redirect, render_template, request,
                   send_from_directory, session, url_for)
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from config import ALERTS_DIR, FACE_DATA_DIR, MODEL_DIR, SERVER_HOST, SERVER_PORT
from database import (STATUSES, acknowledge_alert, admin_exists, create_admin, delete_visitor,
                      get_admin, init_db, last_event, list_alerts, list_visitors,
                      open_alert_count, recent_events, set_access, today_counts)
from logger import get_logger

log = get_logger("server", "server.log")
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024       # a camera frame is about 50 KB
app.secret_key = secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=SERVER_HOST not in ("127.0.0.1", "localhost", "::1"),
)
app.permanent_session_lifetime = timedelta(hours=8)

_lock = threading.Lock()
_state = {"event_id": 0, "status": None, "visitor": None, "ts": 0.0}
_frame = {"jpeg": None, "ts": 0.0}
_enrollment_lock = threading.Lock()
_enrollment = {"status": "idle", "name": None, "message": ""}
_detection_heartbeat = 0.0
def _model_version():
    try:
        return max((MODEL_DIR / name).stat().st_mtime_ns for name in ("gallery.npz", "labels.json"))
    except OSError:
        return 0


_gallery_version = _model_version()
_name_pattern = re.compile(r"^[A-Za-z0-9_-]{2,32}$")
_username_pattern = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
_login_lock = threading.Lock()
_login_failures = {}
CAMERA_TIMEOUT = 3.0                                     # seconds without frames = camera offline


def _int_arg(name, default, low, high):
    try:
        value = int(request.args.get(name, default))
    except ValueError:
        value = default
    return max(low, min(high, value))


@app.errorhandler(Exception)
def handle_error(exc):
    if isinstance(exc, HTTPException):
        return exc
    log.exception("Error while handling %s", request.path)
    return jsonify(error="internal server error"), 500


@app.before_request
def enforce_admin_session():
    if request.endpoint == "static":
        return None

    is_internal = request.path.startswith("/entrance/")
    if is_internal:
        if request.remote_addr not in ("127.0.0.1", "::1"):
            abort(403)
        return None

    if request.endpoint in ("setup", "login"):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            expected = session.get("csrf_token", "")
            supplied = request.form.get("csrf_token", "")
            if not expected or not secrets.compare_digest(expected, supplied):
                abort(400, "Invalid form token. Reload the page and try again.")
        return None

    if not admin_exists():
        if request.path.startswith("/api/"):
            return jsonify(error="Create the administrator account before using the dashboard API."), 503
        return redirect(url_for("setup"))
    if not session.get("admin_username"):
        if request.path.startswith("/api/"):
            return jsonify(error="Administrator login required."), 401
        return redirect(url_for("login", next=request.path))

    if request.method not in ("GET", "HEAD", "OPTIONS"):
        expected = session.get("csrf_token", "")
        supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected, supplied):
            abort(400, "Invalid request token.")
    return None


@app.context_processor
def inject_security_context():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return {
        "csrf_token": session["csrf_token"],
        "admin_username": session.get("admin_username", ""),
    }


@app.route("/setup", methods=["GET", "POST"])
def setup():
    init_db()
    if admin_exists():
        return redirect(url_for("login"))
    error = ""
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        if not _username_pattern.fullmatch(username):
            error = "Username must be 3-32 letters, numbers, dots, dashes, or underscores."
        elif len(password) < 12:
            error = "Choose a password with at least 12 characters."
        else:
            try:
                create_admin(username, generate_password_hash(password))
            except sqlite3.IntegrityError:
                error = "An administrator has already been created. Please sign in."
            else:
                session.clear()
                session["admin_username"] = username
                session["csrf_token"] = secrets.token_urlsafe(32)
                session.permanent = True
                return redirect(url_for("dashboard"))
    return render_template("auth.html", mode="setup", error=error)


@app.route("/login", methods=["GET", "POST"])
def login():
    init_db()
    if not admin_exists():
        return redirect(url_for("setup"))
    error = ""
    remote = request.remote_addr or "unknown"
    now = time.time()
    with _login_lock:
        failures, blocked_until = _login_failures.get(remote, (0, 0.0))
    if request.method == "POST":
        if now < blocked_until:
            error = f"Too many attempts. Try again in {max(1, int(blocked_until - now))} seconds."
        else:
            username = (request.form.get("username") or "").strip()
            admin = get_admin(username)
            password = request.form.get("password") or ""
            if admin and check_password_hash(admin["password_hash"], password):
                with _login_lock:
                    _login_failures.pop(remote, None)
                session.clear()
                session["admin_username"] = admin["username"]
                session["csrf_token"] = secrets.token_urlsafe(32)
                session.permanent = True
                return redirect(url_for("dashboard"))
            with _login_lock:
                failures += 1
                blocked_until = now + 300 if failures >= 5 else 0.0
                _login_failures[remote] = (0 if blocked_until else failures, blocked_until)
            error = "Incorrect username or password."
    return render_template("auth.html", mode="login", error=error)


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.get("/")
def home():
    return redirect("/dashboard")


@app.get("/dashboard")
def dashboard():
    return render_template("soc_dashboard.html", title="Security Operations Center")


# ---- Bridge for Blender and the detection process ----

@app.get("/entrance/state")
def entrance_state():
    with _lock:
        data = dict(_state)
    data["server_time"] = time.time()
    return jsonify(data)


@app.post("/entrance/event")
def entrance_event():
    data = request.get_json(silent=True) or {}
    status = data.get("status")
    if status not in STATUSES:
        return jsonify(error="status must be authorized, unrecognized or revoked"), 400
    with _lock:
        _state.update(event_id=int(data.get("event_id") or 0), status=status,
                      visitor=data.get("visitor"), ts=time.time())
    return jsonify(ok=True)


@app.post("/entrance/frame")
def entrance_frame():
    data = request.get_data()
    if not data:
        return jsonify(error="empty frame"), 400
    with _lock:
        _frame.update(jpeg=data, ts=time.time())
    return jsonify(ok=True)


@app.get("/live.jpg")
def live_frame():
    with _lock:
        data = _frame["jpeg"]
    if data is None:
        abort(404)
    return Response(data, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})


# ---- Dashboard API ----

@app.get("/api/status")
def api_status():
    with _lock:
        online = _frame["jpeg"] is not None and time.time() - _frame["ts"] < CAMERA_TIMEOUT
    return jsonify(server_time=time.time(), camera_online=online, today=today_counts(),
                   open_alerts=open_alert_count(), last_event=last_event())


@app.get("/api/events")
def api_events():
    status = request.args.get("status") or None
    if status and status not in STATUSES:
        return jsonify(error="unknown status filter"), 400
    limit = _int_arg("limit", 50, 1, 500)
    offset = _int_arg("offset", 0, 0, 10_000_000)
    return jsonify(recent_events(limit=limit, status=status, offset=offset))


@app.get("/api/events.csv")
def api_events_csv():
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["id", "time", "status", "visitor", "score", "snapshot"])
    for e in recent_events(limit=10_000):
        score = "" if e["confidence"] is None else round(e["confidence"], 3)
        writer.writerow([e["id"], e["ts"], e["status"], e["visitor"] or "", score, e["snapshot"] or ""])
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=security_events.csv"})


@app.get("/api/alerts")
def api_alerts():
    return jsonify(list_alerts(open_only=request.args.get("open") == "1"))


@app.post("/api/alerts/<int:alert_id>/ack")
def api_ack(alert_id):
    ok = acknowledge_alert(alert_id)
    return jsonify(ok=ok), (200 if ok else 404)


@app.get("/api/visitors")
def api_visitors():
    return jsonify(list_visitors())


@app.post("/api/enrollment")
def api_start_enrollment():
    data = request.get_json(silent=True) or {}
    name = data.get("name")
    if not isinstance(name, str) or not _name_pattern.fullmatch(name):
        return jsonify(error="Name must be 2-32 letters, digits, underscores, or hyphens."), 400
    with _enrollment_lock:
        if time.time() - _detection_heartbeat > 5:
            return jsonify(error="Start camera detection before enrolling a person."), 503
        if _enrollment["status"] in ("queued", "running"):
            return jsonify(error="An enrollment is already in progress."), 409
        if any(person["name"].casefold() == name.casefold() for person in list_visitors()):
            return jsonify(error="That person is already enrolled. Use the existing Grant/Revoke option."), 409
        _enrollment.update(status="queued", name=name, message="Waiting for the camera.")
    return jsonify(ok=True, status="queued"), 202


@app.get("/api/enrollment")
def api_enrollment_status():
    with _enrollment_lock:
        return jsonify(dict(_enrollment))


@app.get("/entrance/enrollment/claim")
def claim_enrollment():
    global _detection_heartbeat, _gallery_version
    with _enrollment_lock:
        _detection_heartbeat = time.time()
        _gallery_version = max(_gallery_version, _model_version())
        if _enrollment["status"] != "queued":
            return jsonify(name=None, gallery_version=_gallery_version)
        name = _enrollment["name"]
        _enrollment.update(status="running", message="Camera enrollment is starting.")
        return jsonify(name=name, gallery_version=_gallery_version)


@app.post("/entrance/enrollment/result")
def enrollment_result():
    global _gallery_version
    data = request.get_json(silent=True) or {}
    status, message = data.get("status"), data.get("message")
    if status not in ("completed", "failed") or not isinstance(message, str):
        return jsonify(error="Invalid enrollment result."), 400
    with _enrollment_lock:
        if _enrollment["status"] != "running":
            return jsonify(error="There is no active enrollment."), 409
        _enrollment.update(status=status, message=message)
        if status == "completed":
            _gallery_version = _model_version()
    return jsonify(ok=True)


@app.delete("/api/visitors/<name>")
def api_delete_visitor(name):
    global _gallery_version
    if not _name_pattern.fullmatch(name):
        return jsonify(error="Invalid person name."), 400
    with _enrollment_lock:
        if _enrollment["status"] in ("queued", "running"):
            return jsonify(error="Wait for the current enrollment to finish before deleting a person."), 409
        if not any(person["name"] == name for person in list_visitors()):
            return jsonify(error="Person not found."), 404
        person_dir = FACE_DATA_DIR / name
        if person_dir.exists():
            shutil.rmtree(person_dir)
        if not delete_visitor(name):
            return jsonify(error="Person could not be removed from the database."), 500
        try:
            from train_model import train_and_save
            names, _, _ = train_and_save(allow_empty=True)
        finally:
            _gallery_version = _model_version()
    return jsonify(ok=True, name=name, remaining=names)


@app.post("/api/visitors/<name>/access")
def api_access(name):
    data = request.get_json(silent=True) or {}
    if not isinstance(data.get("authorized"), bool):
        return jsonify(error='send {"authorized": true} or {"authorized": false}'), 400
    ok = set_access(name, data["authorized"])
    return jsonify(ok=ok), (200 if ok else 404)


@app.get("/alerts/<path:filename>")
def alert_file(filename):
    return send_from_directory(ALERTS_DIR, filename)


def run():
    init_db()
    secure_private_data()
    log.info("Dashboard: http://%s:%s/dashboard", SERVER_HOST, SERVER_PORT)
    try:
        app.run(host=SERVER_HOST, port=SERVER_PORT, threaded=True, debug=False, use_reloader=False)
    except OSError as exc:
        log.error("Could not start the server on port %s (%s). Is another program using that port?",
                  SERVER_PORT, exc)
        raise SystemExit(1)


def secure_private_data():
    if os.name != "nt":
        return
    username = os.environ.get("USERNAME")
    if not username:
        raise RuntimeError("Cannot determine the Windows account for private data permissions.")
    domain = os.environ.get("USERDOMAIN")
    principal = f"{domain}\\{username}" if domain else username
    folders = (FACE_DATA_DIR, MODEL_DIR, ALERTS_DIR, ALERTS_DIR.parent / "Database",
               ALERTS_DIR.parent / "Logs")
    for folder in folders:
        inherited = subprocess.run(
            ["icacls", str(folder), "/inheritance:e", "/T", "/C"],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        if inherited.returncode:
            details = (inherited.stderr or inherited.stdout).strip()
            raise RuntimeError(f"Could not restore inherited permissions on {folder}: {details}")
        result = subprocess.run(
            [
                "icacls", str(folder), "/inheritance:r", "/grant:r",
                f"{principal}:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F",
                "*S-1-5-32-544:(OI)(CI)F",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        if result.returncode:
            details = (result.stderr or result.stdout).strip()
            raise RuntimeError(f"Could not restrict permissions on {folder}: {details}")


if __name__ == "__main__":
    run()
