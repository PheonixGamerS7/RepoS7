"""The two neural-network files used for faces. Downloaded once and checked with SHA-256.

  YuNet  finds faces and their eyes, nose and mouth corners (about 0.2 MB)
  SFace  turns an aligned face into 128 numbers that identify the person (about 37 MB)

Both come from the OpenCV model zoo (open licenses: YuNet MIT, SFace Apache 2.0).
"""
import hashlib
import os
import urllib.request

from config import WEIGHTS_DIR

MODELS = {
    "sface": {
        "file": "face_recognition_sface_2021dec.onnx",
        "sha256": "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
        "urls": [
            "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx",
            "https://huggingface.co/opencv/face_recognition_sface/resolve/main/face_recognition_sface_2021dec.onnx",
        ],
    },
    "yunet": {
        "file": "face_detection_yunet_2023mar.onnx",
        "sha256": "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
        "urls": [
            "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
            "https://huggingface.co/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx",
        ],
    },
}

_verified = {}      # (key, size, modified time) -> True, so a file is hashed only once per run


def path_of(key):
    return WEIGHTS_DIR / MODELS[key]["file"]


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_valid(key):
    """True when the file exists and its checksum matches the official one."""
    path = path_of(key)
    if not path.exists():
        return False
    stat = path.stat()
    stamp = (key, stat.st_size, stat.st_mtime_ns)
    if stamp not in _verified:
        _verified[stamp] = sha256_of(path) == MODELS[key]["sha256"]
    return _verified[stamp]


def download(key, urls=None, show_progress=True):
    """Download one model, trying each source in turn. Returns True when a verified copy is saved."""
    spec = MODELS[key]
    target = path_of(key)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    for url in (urls or spec["urls"]):
        try:
            print(f"  Downloading {spec['file']} from {url.split('/')[2]} ...")
            request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (HomeSecurityModule)"})
            with urllib.request.urlopen(request, timeout=30) as response, open(part, "wb") as out:
                total = int(response.headers.get("Content-Length") or 0)
                done, shown = 0, -1
                while True:
                    chunk = response.read(1 << 20)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
                    if show_progress and total and done * 100 // total // 20 != shown:
                        shown = done * 100 // total // 20
                        print(f"    {done * 100 // total}%")
            if sha256_of(part) != spec["sha256"]:
                print("    The file did not match its official checksum. Trying the next source.")
                part.unlink(missing_ok=True)
                continue
            os.replace(part, target)
            print("    Saved and verified.")
            return True
        except Exception as exc:
            print(f"    Failed: {exc}")
            part.unlink(missing_ok=True)
    return False


def ensure_models(keys=("sface", "yunet")):
    """Make sure each model is present and valid, downloading when needed. Returns {key: bool}."""
    results = {}
    for key in keys:
        results[key] = True if is_valid(key) else download(key)
    return results


def manual_help(key):
    spec = MODELS[key]
    return (f"Download it in your browser from\n    {spec['urls'][0]}\n"
            f"and save it as\n    {path_of(key)}")
