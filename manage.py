#!/usr/bin/env python
"""Smart Home Security Module - one command line for everything.

  python manage.py get-models          download the two face models (once)
  python manage.py doctor              check the setup and say what to fix
  python manage.py enroll NAME         capture face images (add --reset to start over)
  python manage.py people list         show enrolled people and their access
  python manage.py people grant NAME   allow a person to enter
  python manage.py people revoke NAME  block a person (no retraining needed)
  python manage.py people delete NAME  remove a person (then run train again)
  python manage.py train               train the face model and calibrate the threshold
  python manage.py serve               start the server and dashboard
  python manage.py detect              start the camera (add --headless for no window)
  python manage.py simulate            send test events (no camera needed)
  python manage.py test                run the automated tests
"""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "Python"))


def cmd_people(args):
    from config import FACE_DATA_DIR
    from database import delete_visitor, init_db, list_visitors, set_access

    init_db()
    if args.action == "list":
        rows = list_visitors()
        if not rows:
            print("No one enrolled yet. Run: python manage.py enroll YourName")
        for v in rows:
            folder = FACE_DATA_DIR / v["name"]
            count = len(list(folder.glob("*.png"))) if folder.exists() else 0
            access = "GRANTED" if v["authorized"] else "REVOKED"
            print(f"{v['name']:<20} {access:<8} {count:>4} images   enrolled {v['enrolled_at']}")
        return 0
    if args.action in ("grant", "revoke"):
        allowed = args.action == "grant"
        if set_access(args.name, allowed):
            print(f"{args.name}: access {'granted' if allowed else 'revoked'}.")
            return 0
        print(f"No enrolled person named '{args.name}'.")
        return 1
    # delete
    typed = input(f"Type the name '{args.name}' to confirm deletion: ").strip()
    if typed != args.name:
        print("Cancelled.")
        return 1
    folder = FACE_DATA_DIR / args.name
    if folder.exists():
        shutil.rmtree(folder)
    delete_visitor(args.name)
    print(f"Deleted '{args.name}'. Run: python manage.py train")
    return 0


def build_parser():
    parser = argparse.ArgumentParser(prog="manage.py", description="Smart Home Security Module")
    sub = parser.add_subparsers(dest="command", required=True)

    doctor = sub.add_parser("doctor", help="check the setup")
    doctor.add_argument("--no-camera", action="store_true", help="skip the camera check")

    enroll = sub.add_parser("enroll", help="capture face images for a person")
    enroll.add_argument("name")
    enroll.add_argument("--reset", action="store_true", help="delete existing images first")
    enroll.add_argument("--detector", choices=["auto", "haar"], default="auto",
                        help="haar = skip the YuNet detector")

    people = sub.add_parser("people", help="manage enrolled people")
    people_sub = people.add_subparsers(dest="action", required=True)
    people_sub.add_parser("list")
    for action in ("grant", "revoke", "delete"):
        p = people_sub.add_parser(action)
        p.add_argument("name")

    sub.add_parser("get-models", help="download the two face models (once)")
    sub.add_parser("train", help="train the face model")
    sub.add_parser("serve", help="start the server and dashboard")
    detect = sub.add_parser("detect", help="start camera recognition")
    detect.add_argument("--headless", action="store_true", help="run without a camera window")
    detect.add_argument("--detector", choices=["auto", "haar"], default="auto",
                        help="haar = skip the YuNet detector")
    simulate = sub.add_parser("simulate", help="send test visitor events")
    simulate.add_argument("--gap", type=float, default=12.0, help="seconds between events")
    sub.add_parser("test", help="run the automated tests")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.command == "doctor":
            from doctor import run
            return run(check_camera=not args.no_camera)
        if args.command == "get-models":
            import weights
            results = weights.ensure_models()
            for key, ok in results.items():
                if not ok:
                    print(f"\nCould not download the {key} model automatically.\n{weights.manual_help(key)}")
            print("\nBoth models are ready." if all(results.values()) else
                  "\nSome models are missing (see above).")
            return 0 if results["sface"] else 1
        if args.command == "enroll":
            from enroll import enroll
            saved = enroll(args.name, reset=args.reset, use_yunet=args.detector != "haar")
            print(f"Saved {saved} new images for '{args.name}'. Next: python manage.py train")
            return 0
        if args.command == "people":
            return cmd_people(args)
        if args.command == "train":
            from train_model import main as train_main
            return train_main()
        if args.command == "serve":
            from server import run
            run()
            return 0
        if args.command == "detect":
            from detect_visitor import run
            return run(headless=args.headless, use_yunet=args.detector != "haar")
        if args.command == "simulate":
            from simulate import run
            return run(gap=args.gap)
        if args.command == "test":
            return subprocess.call([sys.executable, "-m", "unittest", "discover", "-s",
                                    str(ROOT / "tests"), "-v"])
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0
    except ValueError as exc:
        print(f"Error: {exc}")
    except FileNotFoundError as exc:
        print(f"Error: {exc}")
    except RuntimeError as exc:
        print(f"Error: {exc}")
    except SystemExit as exc:
        print(exc.code if isinstance(exc.code, str) else "Stopped.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
