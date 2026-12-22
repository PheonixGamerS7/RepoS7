# Project_JARS: Smart Home Security Module

This repository also contains the separate [Printer Management System](./printer_management/),
which stores print-job records in Supabase. Its credentials and print history are not stored in GitHub.

A front-door face-recognition system. A webcam identifies each visitor. Enrolled people are
let in: the door opens in a 3D Blender house. Anyone else, or a person whose access has been
revoked, is denied: the door stays shut, an alert and a snapshot are saved, and the dashboard shows it.

Built with Python, OpenCV, Flask (server and dashboard), SQLite (database), and Blender 5.3 (the 3D house).

**Recognition engine:** OpenCV's YuNet detector finds the face and its landmarks, and the SFace
network turns the aligned face into a 128-number fingerprint. Fingerprints are compared with a
cosine similarity (1.0 = identical). This replaced the first version's Haar + LBPH method, which
struggled with bright rooms and windows behind the visitor. A decision takes two matching frames,
about a tenth of a second.

## 1. Folder layout

```
Home_Security_Module/
├── manage.py               one command for everything
├── setup.bat               creates the virtual environment, installs everything, downloads the models
├── start_all.bat           starts the server, the camera and the dashboard
├── requirements.txt
├── Python/
│   ├── config.py           all settings (change them here)
│   ├── weights.py          downloads and verifies the two face models
│   ├── enroll.py           guided face capture
│   ├── train_model.py      builds the face gallery and calibrates the threshold
│   ├── recognizer.py       fingerprints, matching and visit decisions
│   ├── detect_visitor.py   live camera loop
│   ├── events.py           saves decisions, alerts and snapshots
│   ├── server.py           Flask server, API and dashboard
│   ├── simulate.py         test visitors without a camera
│   ├── doctor.py           health check
│   ├── database.py, face_utils.py, logger.py
│   ├── templates/              SOC dashboard, login and first-run setup pages
│   ├── static/                 supplied SOC styling and dashboard client
│   ├── weights/            the two model files (downloaded by get-models)
│   └── model/              your trained gallery (created by train)
├── Blender/
│   ├── house_security.blend  ready-made house scene (optional)
│   ├── build_house.py      builds the house, cameras, light, sign and visitor
│   └── door_controller.py  live or demo animation
├── tests/                  automated tests
├── Face_Data/              enrolled face photos (private, created by enroll)
├── Database/               security.db (created automatically)
├── Alerts/                 snapshots of denied visits
└── Logs/                   log files
```

## 2. Setup (once)

1. Extract the zip so the project is at `D:\Project JARS\Project_JARS\Home_Security_Module`.
2. Double-click `setup.bat`. It creates `venv`, installs the packages, downloads the two face models
   (about 37 MB) and runs a health check. If it reports a timeout, check your internet, proxy or VPN,
   and run it again.
3. Open a terminal in the project folder and activate the environment:
   - Command Prompt: `venv\Scripts\activate`
   - PowerShell: `.\venv\Scripts\Activate.ps1`
     (if PowerShell blocks it, run once: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`)

Every command below is run from the project folder with the environment active.

On the first launch, open the dashboard and create the single administrator account. Use a unique
password with at least 12 characters. The password is stored as a one-way hash; other dashboard
pages and APIs require the administrator session.

**If the model download fails:** run `python manage.py get-models` again. If it still fails, open
the link it prints in your browser, save the file into `Python\weights\` under the exact name shown,
and run `python manage.py doctor` to confirm. The files are checked against official SHA-256 checksums.

**Upgrading from the first version?** Extract this zip over the old folder, then: delete the old
`Face_Data\*` folders and `Database\security.db`, run `python manage.py get-models`, and enroll
everyone again. The old photos and scores are not compatible.

## 3. Enroll people (once per person)

```
python manage.py enroll Alice
```

- Stand where visitors will stand, in the lighting you will have at the door.
- Follow the on-screen pose instructions (straight, left, right, up, down, closer, back, smile).
  Press **Q** to stop early; progress is kept.
- Enroll **at least two people**. Calibration needs two.
- Names: 2 to 32 letters, digits, `_` or `-`, no spaces.

Then train (a few seconds) and check the system:

```
python manage.py train
python manage.py doctor
```

`train` prints the threshold and how well enrolled people and strangers separate. Run it again
after enrolling, re-enrolling or deleting anyone, and restart `detect` afterwards.

With the server and camera running, you can also add someone from the dashboard's **Enrolled people**
panel. Enter a new name and choose **Enroll & authorize**. Detection pauses while the guided camera
capture runs, then the gallery is trained and detection resumes. Follow the prompts in the camera
window; the new person is authorized only after training succeeds.
Use **Delete** beside a person to remove their enrollment photos and database record; the face gallery
is retrained automatically. Grant and Revoke continue to change access without retraining.

## 4. Daily use

- Double-click `start_all.bat`. It opens the server and camera windows and the dashboard.
- Or run them yourself in two terminals: `python manage.py serve` and `python manage.py detect`.
- Dashboard: http://127.0.0.1:5000/dashboard

The camera window shows the match score under the picture, for example `Alice  0.78`. The bottom-right
shows the detector in use (`yunet` or `haar`), the frame rate and the processing time per frame.

The dashboard uses the supplied SOC-style interface and shows the live backend camera, today's
counts, open alerts, visits, and enrolled people. The YuNet/SFace recognition process keeps analyzing
camera frames continuously; the browser refreshes only the display, so it does not add a multi-second
recognition polling delay.

Managing people:

```
python manage.py people list
python manage.py people revoke Alice
python manage.py people grant Alice
python manage.py people delete Alice      (then run train)
```

## 5. Blender house

1. Open Blender 5.3 and switch to the **Scripting** workspace.
2. Open the scene: **File > Open > `Blender\house_security.blend`**.
   To rebuild it instead: Text Editor > Open `Blender\build_house.py` > Run Script, then
   File > Save As `Blender\house_security.blend`.
3. Text Editor > Open `Blender\door_controller.py` > Run Script. The door and sign now follow the server.
4. Keep the server running (`start_all.bat`). Every visit now plays in the house.
5. Without a camera: `python manage.py simulate` sends three test visits 12 seconds apart. The whole
   sequence plays in Blender in about 35 seconds.

**Demo mode** (no server needed): change `MODE = "live"` to `MODE = "demo"` in `door_controller.py`,
Run Script, then press **Space** in the viewport to play a 30-second scene.

**Cameras:** the active camera is the security camera (Numpad 0 shows it). For a view of the
whole front, select `OverviewCam` in the Outliner and press **Ctrl+Numpad 0**.

| Situation | Status light | Sign | Door |
|---|---|---|---|
| Enrolled person | green | WELCOME name | opens, waits, closes |
| Unknown person | red, flashing | ACCESS DENIED | stays shut |
| Revoked person | amber, flashing | ACCESS REVOKED | stays shut |
| Nobody | off | SECURE | shut |
| Server not running | off | OFFLINE | shut |

`door_controller.py` has its own `SERVER_URL`. If you change `SERVER_PORT` in `config.py`,
change it there too.

## 6. How a decision is made

- The camera is read in a background thread, so every analysed frame is the newest one.
- Each frame: the largest face is found and aligned, checked for blur and lighting, turned into a
  fingerprint and compared with everyone enrolled. A person's score is the average of their best
  three matching photos. The best person counts as a match when the score reaches the threshold.
- **Granted** when 2 frames in a row window of 4 match the same enrolled person.
  **Denied** when 3 frames say the face is unknown.
- If two different people seem to match, or a visit is still undecided after 2.5 seconds, it is denied.
  Uncertain always means denied.
- Each visit gets one decision, so someone standing at the door does not create repeated alerts,
  and no recognition work is done while they stay.
- A recognized person whose access is revoked is logged as **revoked**.

**Threshold.** The official value for this model is 0.363. `train` keeps that value, or raises it
(up to 0.55) when other enrolled people look similar to each other. The numbers are in
`Python/model/calibration.json`. To set your own value, change `DEFAULT_THRESHOLD` and set
`USE_CALIBRATED_THRESHOLD = False` in `config.py`. With only one person enrolled, `DEFAULT_THRESHOLD` is used.

## 7. Settings (`Python/config.py`)

| Setting | What it does | Default |
|---|---|---|
| `CAMERA_INDEX` | Which webcam to use (0 = first) | 0 |
| `MIN_FACE_PX` | Smallest face that counts, in pixels wide | 80 |
| `DEFAULT_THRESHOLD` | Match cut-off before calibration (higher = stricter) | 0.40 |
| `THRESHOLD_LIMITS` | Range the calibrated threshold stays inside | 0.363 to 0.55 |
| `USE_CALIBRATED_THRESHOLD` | Use the value `train` calculates | True |
| `VOTE_GRANT`, `VOTE_DENY` | Frames needed to grant, and to deny | 2, 3 |
| `MAX_DECIDE_SECONDS` | Undecided after this long means denied | 2.5 |
| `MIN_SHARPNESS`, `BRIGHTNESS_RANGE` | Blur and lighting checks | 12, 35 to 235 |
| `SERVER_PORT` | Port for the dashboard and Blender | 5000 |

## 8. Troubleshooting

| Problem | Fix |
|---|---|
| `The face-recognition model is missing` | Run `python manage.py get-models` (see Setup if it fails). |
| `No trained model found` | Enroll at least one person, then run `python manage.py train`. |
| `photos from the old version were skipped` | Run `python manage.py enroll NAME --reset`, then `train`. |
| `Camera did not open` | Set `CAMERA_INDEX` to 1. Close other apps that use the camera (Teams, Zoom, the Camera app). |
| Faces are never detected (bottom-right says `yunet`) | Run `python manage.py detect --detector haar` (and the same for `enroll`). Tell me if this fixes it. |
| Enrolled person is often denied | Re-enroll with `enroll Name --reset` in the lighting you use at the door, then `train` and restart `detect`. |
| Stranger is granted | Raise `DEFAULT_THRESHOLD` (for example 0.5), set `USE_CALIBRATED_THRESHOLD = False`, and restart `detect`. |
| Dashboard says "Server offline" | Start the server: `python manage.py serve`, or `start_all.bat`. |
| Port 5000 already in use | Another program uses it. Change `SERVER_PORT` in `config.py` and in `door_controller.py`. |
| Blender door does not move | Check the server is running and the sign does not say OFFLINE. Check `MODE` is `"live"`. |
| Blender says `not found. Run build_house.py first` | Run `build_house.py`, or open the ready-made `house_security.blend`. |
| Setup fails with a timeout | Check internet, proxy or VPN, and run `setup.bat` again. |

## 9. Tests

```
python manage.py test
```

The automated tests cover the database, decisions, image checks, matching and calibration, training,
the detector and camera, the model download, the server API, and the Blender controller logic.
One test needs the face models and is skipped until `get-models` has run.

## 10. Security and privacy

- The server listens only on this PC (`127.0.0.1`). One administrator account is required, passwords
  are hashed, state-changing requests require CSRF tokens, and login attempts are rate-limited.
- On Windows, server startup restricts permissions on the database, face photos, model gallery,
  alerts and logs to the current account, SYSTEM and local Administrators. SQLite is not encrypted
  by this application; enable BitLocker on the drive for encryption at rest.
- `Face_Data/` and `Alerts/` contain photos of people. Do not share them or sync them to the cloud.
- There is no liveness check. A printed photo or a phone screen showing an enrolled person may be accepted.
  For real use, add a second factor, such as a PIN or a badge.

## 11. Known limits and next steps

- One face is used per frame (the largest one).
- Accuracy is much better than the first version, but still depends on lighting and on enrolling in
  the conditions you will use. Enroll at the door, not at a desk with different light.
- The demo scene is fixed at 30 seconds. Change `DEMO_SCRIPT` in `door_controller.py` to change it.
- Blender must run `door_controller.py` again after you reopen the `.blend` file.

## 12. Third-party models

Downloaded from the OpenCV model zoo: YuNet face detector (MIT license) and SFace face recognizer
(Apache 2.0 license).
