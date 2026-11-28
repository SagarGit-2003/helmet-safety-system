# 🏍️ AI Automated Helmet Violation & Safety Enforcement System

An end-to-end intelligent traffic enforcement platform combining **YOLOv8** computer vision, **ByteTrack** multi-object tracking, and **EasyOCR** with custom Indian license plate heuristics to detect motorcyclists without helmets and automatically issue violations.

---

## 🌟 Key Features

- **Automated Helmet Detection**: Real-time identification of motorcycles, riders, and helmet compliance using a custom-trained YOLOv8 model.
- **ALPR & High-Accuracy Plate OCR**:
  - Automatically localizes number plates and isolates license characters.
  - Custom heuristic post-processor for Indian HSRP (High Security Registration Plates):
    - Strips mounting rivet noise artifacts (e.g., misread `9` digits).
    - Position-aware character/digit disambiguation (Letters: State/Series vs Digits: District/Registration).
    - Fuzzy state-code lookup via Levenshtein edit distance.
- **Dual Enforcement Path**:
  - **Registered Vehicles**: Matched to organization riders with automated multi-tier disciplinary actions (Warning 1, Warning 2, Monetary Challan).
  - **Unregistered Vehicles**: Logged into an `AnonymousViolation` queue with photographic evidence for security verification.
- **Officer Review Dashboard**: Web-based control center to approve/dismiss pending violations, monitor live streams, inspect uploaded videos, and manage rider accounts.
- **Rider Self-Service Portal**: Allows vehicle owners to track safety records, review issued challans, and manage their registered vehicles.
- **Tenant Isolation**: Multi-organization support allowing institutions, campuses, or branches to run independently without plate collisions.

---

## 🛠️ Architecture & Tech Stack

```text
[ Video Stream / Upload ]
          │
          ▼
[ YOLOv8 Object Detection ] ── (Motorcycle, Rider, Helmet, Plate)
          │
  [ Helmet Check ]
   ├── Compliant ──> Discard Frame
   └── Missing   ──> [ Crop License Plate ]
                             │
                             ▼
                    [ Preprocessing & EasyOCR ]
                             │
                    [ Plate Grammar Sanitizer ]
                             │
                    [ Django Backend & Database ]
                             │
          ┌──────────────────┴──────────────────┐
          ▼                                     ▼
 [ Registered Offence ]                [ Anonymous Violation ]
 (Warning / Fine Challan)              (Officer Review Queue)
```

- **Backend**: Python 3.11, Django 5, Django REST Framework
- **Computer Vision & AI**: Ultralytics YOLOv8, OpenCV, EasyOCR, PyTorch
- **Frontend**: Django Templates, TailwindCSS, HTML5 Canvas / Video API
- **Database**: SQLite (Development) / PostgreSQL (Production ready)

---

## 🚀 Getting Started

### 1. Prerequisites
- Python 3.10+ installed
- CUDA-compatible GPU (recommended for real-time video inference, CPU supported)

### 2. Clone the Repository
```bash
git clone https://github.com/<YOUR_USERNAME>/helmet-safety-system.git
cd helmet-safety-system
```

### 3. Create a Virtual Environment & Install Dependencies
```bash
python -m venv venv

# On Windows:
venv\Scripts\activate

# On Linux/macOS:
source venv/bin/activate

pip install -r requirements.txt
```

### 4. Database Setup & Migrations
```bash
python manage.py makemigrations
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
│── cv_engine/                # YOLOv8 detector, stream processor & OCR heuristics
│   ├── detector.py           # Core detection, plate cropping & character sanitizer
│   ├── stream_processor.py   # Asynchronous RTSP & video processing pipeline
│   └── best.pt               # Trained YOLO weights for helmet & rider detection
│── violations/               # Violation models, officer approval workflows & UI views
│── vehicles/                 # Vehicle registration & multi-tenancy models
│── accounts/                 # User authentication & custom auth backends
│── config/                   # Django settings and URL configurations
│── media/                    # Proof snapshots and violation images
│── requirements.txt          # Python dependencies
│── manage.py                 # Django management script
└── README.md                 # Project documentation
```

---

## 📜 License
This project is licensed under the MIT License - see the LICENSE file for details.
