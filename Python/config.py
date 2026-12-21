"""Central settings for the Smart Home Security Module.

Paths are built from the project folder, so the project works wherever it is
copied. Change values here instead of editing the other files.
"""
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PYTHON_DIR = PROJECT_ROOT / "Python"

FACE_DATA_DIR = PROJECT_ROOT / "Face_Data"      # one sub-folder per enrolled person
MODEL_DIR = PYTHON_DIR / "model"                # gallery.npz, labels.json, calibration.json
WEIGHTS_DIR = PYTHON_DIR / "weights"            # the two neural-network files (downloaded once)
DB_PATH = PROJECT_ROOT / "Database" / "security.db"
ALERTS_DIR = PROJECT_ROOT / "Alerts"            # snapshots of denied visitors
LOGS_DIR = PROJECT_ROOT / "Logs"

for _folder in (FACE_DATA_DIR, MODEL_DIR, WEIGHTS_DIR, DB_PATH.parent, ALERTS_DIR, LOGS_DIR):
    _folder.mkdir(parents=True, exist_ok=True)

# Camera
CAMERA_INDEX = 0                    # 0 = first webcam. Try 1 if the wrong camera opens.
FRAME_WIDTH = 640
FRAME_HEIGHT = 480

# Face detection and image quality
DETECT_SCORE = 0.7                  # minimum detector confidence
MIN_FACE_PX = 80                    # smallest face width (pixels) that is analysed
ENROLL_MIN_FACE_PX = 110            # faces must be this big while enrolling (stand close)
MIN_SHARPNESS = 12.0                # blur check on the aligned face. Lower = more blur allowed.
BRIGHTNESS_RANGE = (35, 235)        # allowed average gray level (too dark / too bright)
ENROLL_INTERVAL = 0.3               # seconds between saved enrollment images

# Recognition. The score is a cosine similarity: HIGHER = closer match (1.0 = identical).
DEFAULT_THRESHOLD = 0.40            # used until you train, or when only one person is enrolled
USE_CALIBRATED_THRESHOLD = True     # use the threshold that train_model.py calculates
THRESHOLD_LIMITS = (0.363, 0.55)    # the calibrated value always stays inside this range
TOP_K = 3                           # a person's score = average of their 3 best matching photos

# Visit decisions
VOTE_WINDOW = 4                     # recent face results kept per visit
VOTE_GRANT = 2                      # matching results needed to grant access
VOTE_DENY = 3                       # "unknown" results needed to deny access
VISIT_TIMEOUT = 1.5                 # seconds without a face before the visit is closed
MAX_DECIDE_SECONDS = 2.5            # still undecided after this long = denied (fail-safe)

# Server: bridge for Blender and the dashboard
SERVER_HOST = "127.0.0.1"           # this PC only. Use 0.0.0.0 only on a trusted network.
SERVER_PORT = 5000
SERVER_URL = f"http://{SERVER_HOST}:{SERVER_PORT}"
LIVE_FRAME_EVERY = 0.2              # seconds between camera frames sent to the dashboard
