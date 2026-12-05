# 🏍️ AI Automated Helmet Violation & Safety Enforcement System

An end-to-end intelligent traffic enforcement platform combining **YOLOv8** computer vision and **EasyOCR** with a **4-stage plate similarity engine** and **self-service organization onboarding** to detect motorcyclists without helmets, identify both registered and anonymous repeat offenders accurately, and manage enforcement end-to-end.

---

## 🌟 Unique & Key Features

### 1. Zero Pre-Maintained Database (Self-Service Rider Onboarding)
- **No Manual Data Entry Needed**: Organizations do **not** have to pre-build or import massive rider/vehicle spreadsheets.
- **Unique Join Code Onboarding**: When an admin registers an organization, the system auto-generates a unique 8-character **Join Code** (1-click copyable from the dashboard).
- **Rider-Driven Fleet Registry**: Riders sign up on their own, enter their organization's Join Code, and register or remove their own vehicles directly from the Rider Portal — automatically building and maintaining the organization's live database.
- **Strict Multi-Tenant Isolation**: Multiple campuses, companies, or traffic zones can run independently on the same instance without vehicle plate collisions or cross-organization data leaks.

### 2. Solving Number Plate Misreads via Multi-Stage Similarity Matching
Real-world CCTV cameras frequently misread 1–2 characters due to motion blur, camera angle, lighting glare, or physical High-Security Registration Plate (HSRP) mounting screws (e.g., misreading `GJ06KE4577` as `GJ06KE4527` or `HP10...`). Instead of relying on fragile exact-text matching, this system solves plate identification using a multi-layered pipeline:
- **Top-5 Sharpness Frame Selection & Temporal Voting**: Scores candidate frames by plate area and image sharpness, runs EasyOCR only on the 5 clearest frames, and performs character-by-character majority voting.
- **Indian HSRP Grammar Sanitizer**: Strips mounting rivet artifacts, enforces the official Indian plate format (`[2 State Letters][2 District Digits][1–2 Series Letters][4 Digits]`), and auto-corrects state codes via Levenshtein edit distance.
- **4-Stage Smart Similarity Matcher**:
  1. **Exact Match** (case-insensitive normalized comparison)
  2. **6-Character Suffix Match** (matches series + 4-digit registration tail, tolerating prefix noise)
  3. **Levenshtein Edit Distance (`≤ 2`)** against known plates in the organization
  4. **Optical Digit-Confusion Correction (`≤ 3` edits)**: Tests targeted optical substitutions (`2 ↔ 7`, `5 ↔ 7`, `1 ↔ 7`, `0 ↔ 8`, `6 ↔ 8`, `N/M ↔ 0`) to recover exact matches.

### 3. Anonymous Rider Identification & Repeat Tracking (Same Similarity Strategy)
Even when a violator is **not registered** in the organization, the system prevents them from slipping through unrecognized across repeat visits:
- **Human-in-the-Loop Verification**: Unregistered detections appear in the **Officer Review Queue** with a **click-to-zoom photographic proof modal** and an editable plate field so officers can verify or manually fix blurry reads from the image.
- **Auto-Named Visitor Watchlist (`Visitor #001`)**: Confirming an anonymous detection saves an `AnonymousRider` profile auto-named sequentially per organization (`Visitor #001`, `Visitor #002`, ...) alongside the verified plate. Officers can optionally rename any visitor (e.g., `"Delivery Bike"`, `"Contractor"`) and attach notes.
- **OCR Alias Memory & Retroactive Linking**: If OCR read `GJ06KE4527` and an officer corrects it to `GJ06KE4577`, the system stores `GJ06KE4527` as an OCR alias for that visitor and retroactively links older matching detections.
- **2-Tier Live Matching & Repetition Badges**: Future camera detections check **Registered Vehicles first**, then **Saved Anonymous Riders (canonical plate + aliases)** using the exact same similarity engine — displaying repeat alerts (`1st Sighting`, `⚠️ Repeat Rider • 2 Violations`, `🚨 Repeat Offender • 3+ Violations`) right in the Review Queue and Officer Dashboard.

### 4. Enforcement, Review & Dashboard Capabilities
- **Automated Helmet & Plate Detection**: Custom-trained YOLOv8 model identifies motorcycles, helmeted/non-helmeted riders, and license plates in real time, pairing each violator with their nearest plate via spatial IoU/proximity.
- **Live CCTV Monitor & Video Upload Streaming**: Watch real-time AI bounding-box overlays on both live camera feeds and uploaded `.mp4`/`.avi` surveillance videos, with quick navigation across all officer views.
- **Progressive Penalty Escalation**: Registered riders receive `Warning 1` (`₹0`) → `Warning 2` (`₹0`) → escalating fines (`₹300` + `₹150` per additional offence) with due dates.
- **Unified Chronological Table & Non-Destructive Selection**:
  - **All Records** merges registered and unregistered violations newest-first so the latest detection always appears at the top.
  - **Select Mode (`☑️ Select`)** lets officers select single or multiple rows and remove them from the dashboard table view without deleting records from the database (with **↺ Restore Hidden** available anytime).
  - **Persistent Approval & Re-Review**: Approved records display an **`Approved`** status badge on the dashboard while keeping the **Review** action available to inspect, update, or dismiss records anytime.

---

## 🛠️ Architecture & Tech Stack

```text
[ Live CCTV Stream / Uploaded Video ]
                 │
                 ▼
    [ YOLOv8 Object Detection ]  ── (Rider, Helmet / No-Helmet, Plate)
                 │
          [ Helmet Check ]
           ├── Compliant ──▶ Ignore
           └── Violation ──▶ [ Top-5 Sharpest Frames + EasyOCR ]
                                          │
                              [ HSRP Grammar Sanitizer ]
                                          │
                          [ 4-Stage Similarity Matcher ]
                           ├── 1. Registered Fleet (Vehicle) ──▶ [ Offence Record ]
                           │                                      (Warning / Challan)
                           └── 2. Saved Visitors (AnonymousRider + OCR Aliases)
                                                              ──▶ [ AnonymousViolation ]
                                                                  (Review Queue & Repeat Count)
```

- **Backend**: Python 3.11, Django 5, Django REST Framework
- **Computer Vision & AI**: Ultralytics YOLOv8, OpenCV, EasyOCR, PyTorch
- **Frontend**: Django Templates, TailwindCSS, HTML5 / Vanilla JavaScript
- **Database**: SQLite (Development) / PostgreSQL (Production ready)

---

## 🚀 Getting Started

### 1. Prerequisites
- Python 3.10+ installed
- CUDA-compatible GPU recommended for real-time inference (CPU supported)

### 2. Clone the Repository
```bash
git clone https://github.com/SagarGit-2003/helmet-safety-system.git
cd helmet-safety-system
```

### 3. Create / Activate Virtual Environment & Install Dependencies
```bash
python -m venv venv

# On Windows (PowerShell):
venv\Scripts\Activate.ps1

# On Windows (Git Bash):
source venv/Scripts/activate

# On Linux/macOS:
source venv/bin/activate

pip install -r requirements.txt
```

### 4. Database Setup & Migrations
```bash
python manage.py migrate
python manage.py createsuperuser
```

### 5. Run the Server
```bash
python manage.py runserver
```
Visit `http://127.0.0.1:8000/` in your browser.

---

## 📂 Project Structure

```text
helmet_safety_system/
├── cv_engine/                # YOLOv8 detector, stream processor & HSRP OCR sanitizer
│   ├── detector.py           # Core YOLO inference, plate cropping & character sanitizer
│   ├── stream_processor.py   # Asynchronous RTSP & video processing pipeline
│   └── best.pt               # Trained YOLO weights for helmet, rider & plate detection
├── violations/               # Enforcement models, similarity matching, officer & rider views
│   ├── models.py             # Organization, UserProfile, Offence, AnonymousRider, AnonymousViolation
│   ├── services.py           # 4-stage plate similarity engine, repetition counter & cooldown logic
│   ├── cv_engine.py          # Top-5 frame voting & 2-tier fleet/visitor resolution
│   ├── views.py              # Officer dashboard, review queue, live monitor & rider portal
│   └── templates/            # TailwindCSS UI templates
├── vehicles/                 # Rider vehicle registration & multi-tenancy models
├── accounts/                 # Custom email/username authentication backends
├── api/                      # REST API endpoints & serializers
├── config/                   # Django settings and URL routing
├── media/                    # Proof snapshots and temporary video uploads
├── requirements.txt          # Python dependencies
├── manage.py                 # Django management script
└── README.md                 # Project documentation
```

---

## 📜 License
This project is licensed under the MIT License - see the LICENSE file for details.
