"""
Consolidated Detection Engine for Django views.
Uses HelmetDetectorService from cv_engine app for YOLO + OCR,
and handles Django-specific tasks (DB writes, proof images, streaming).
"""
import os
import re
import cv2
import time
import difflib
from collections import Counter
from PIL import Image
from io import BytesIO
from django.core.files.base import ContentFile
from django.utils import timezone

from cv_engine.detector import HelmetDetectorService, sanitize_indian_plate
from vehicles.models import Vehicle
from .services import process_violation, log_anonymous_violation


# ── Lazy Singleton ──────────────────────────────────────────────────────
# The detector is heavy (~500MB+ in GPU RAM). Load it once, on first use,
# instead of at module import time.
_detector_instance = None


def get_detector():
    global _detector_instance
    if _detector_instance is None:
        _detector_instance = HelmetDetectorService()
    return _detector_instance


# ── Cooldown / Rate Limiting ────────────────────────────────────────────
PLATE_COOLDOWN_CACHE = {}
COOLDOWN_SECONDS = 60


def is_on_cooldown(plate_text):
    """
    Prevents duplicate DB writes for the same plate within COOLDOWN_SECONDS.
    Uses per-plate tracking with high similarity threshold (>=0.85) to avoid
    falsely suppressing different vehicles from the same district.
    """
    if not plate_text or plate_text == "UNKNOWN":
        return False

    now = time.time()

    # Expire old entries
    expired = [k for k, v in list(PLATE_COOLDOWN_CACHE.items()) if now - v > COOLDOWN_SECONDS]
    for k in expired:
        del PLATE_COOLDOWN_CACHE[k]

    # Exact or high-confidence fuzzy match (>= 85%) against recently seen plates
    for cached_plate in PLATE_COOLDOWN_CACHE:
        if plate_text == cached_plate:
            return True
        if len(plate_text) >= 7 and len(cached_plate) >= 7:
            if difflib.SequenceMatcher(None, plate_text, cached_plate).ratio() >= 0.85:
                return True

    return False


# ── Temporal Voting & Plate Resolution ──────────────────────────────────

from cv_engine.detector import HelmetDetectorService, sanitize_indian_plate, _edit_distance


# ── Registered Fleet Smart Matcher ──────────────────────────────────────

def find_matching_registered_vehicle(plate_candidate, organization=None):
    """
    Matches an OCR candidate against registered vehicles using:
      1. Exact match (case-insensitive)
      2. High-confidence suffix match (Series + 4-digit number: e.g. 'JP2989')
      3. Optical edit-distance match (Levenshtein distance <= 4 with prefix tolerance)
    """
    if not plate_candidate or plate_candidate == "UNKNOWN":
        return None

    clean = re.sub(r'[^A-Z0-9]', '', plate_candidate.upper())
    base_query = Vehicle.objects.all()
    if organization:
        base_query = base_query.filter(organization=organization)

    # 1. Exact match
    exact = base_query.filter(plate_number__iexact=clean).first()
    if exact:
        return exact.plate_number

    # 2. Suffix match (last 6 characters: series + 4 digits: e.g. "JP2989")
    if len(clean) >= 8:
        suffix = clean[-6:]
        suffix_matches = list(base_query.filter(plate_number__iendswith=suffix))
        if len(suffix_matches) == 1:
            print(f"[SMART FLEET MATCH] Candidate '{clean}' suffix matched registered vehicle '{suffix_matches[0].plate_number}'")
            return suffix_matches[0].plate_number
        elif len(suffix_matches) > 1:
            best = min(suffix_matches, key=lambda v: _edit_distance(clean, v.plate_number))
            if _edit_distance(clean, best.plate_number) <= 4:
                print(f"[SMART FLEET MATCH] Candidate '{clean}' matched best registered vehicle '{best.plate_number}'")
                return best.plate_number

    # 3. Overall Levenshtein distance <= 2
    for v in base_query.all():
        if _edit_distance(clean, v.plate_number) <= 2:
            print(f"[SMART FLEET MATCH] Candidate '{clean}' fuzzy matched registered vehicle '{v.plate_number}'")
            return v.plate_number

    # 4. Digit-aware optical confusion correction (fixes 5<->7, 2<->7, N<->0, etc.)
    # For candidates within edit distance 3 of a registered plate, try correcting each digit
    # position using the digit optical confusion map to see if an exact match results.
    DIGIT_OPTICAL_CONFUSIONS = {
        '2': '7', '7': '2', '5': '7', '1': '7',
        '0': '8', '8': '0', '6': '8', 'N': '0', 'M': '0',
    }
    for v in base_query.all():
        reg_plate = v.plate_number
        if abs(len(clean) - len(reg_plate)) > 1:
            continue
        if _edit_distance(clean, reg_plate) > 3:
            continue
        # Try correcting digit positions in the candidate one at a time
        corrected = list(clean)
        for i, ch in enumerate(corrected):
            if ch in DIGIT_OPTICAL_CONFUSIONS:
                alt = DIGIT_OPTICAL_CONFUSIONS[ch]
                corrected[i] = alt
                if ''.join(corrected) == reg_plate:
                    corrected_str = ''.join(corrected)
                    print(f"[DIGIT CORRECTION] Candidate '{clean}' corrected '{ch}' -> '{alt}' at pos {i} -> '{corrected_str}' matched '{reg_plate}'")
                    return reg_plate
                corrected[i] = ch  # revert if no match

    return None


# ── Temporal Voting & Plate Resolution ──────────────────────────────────

def perform_temporal_voting(ocr_results, organization=None):
    """
    Performs majority voting and sanity checks across OCR results from the best candidate frames.
    Includes smart registered vehicle resolution (exact, suffix, and fuzzy matching).
    Example: ['GJ06JP2989', 'QJ06EJP2989', 'GJ06P2989', 'GJ06JP2989'] -> 'GJ06JP2989'
    """
    if not ocr_results:
        return "UNKNOWN"

    cleaned_plates = []
    for raw in ocr_results:
        if not raw or raw == "UNKNOWN":
            continue
        sanitized = sanitize_indian_plate(raw)
        if sanitized != "UNKNOWN":
            cleaned_plates.append(sanitized)
        else:
            clean_raw = re.sub(r'[^A-Z0-9]', '', raw.upper())
            if len(clean_raw) >= 6:
                cleaned_plates.append(clean_raw)

    if not cleaned_plates:
        return "UNKNOWN"

    # 1. Registered Vehicle Priority Check: Does any candidate match a registered plate in DB?
    for cand in cleaned_plates:
        matched_reg = find_matching_registered_vehicle(cand, organization=organization)
        if matched_reg:
            return matched_reg

    # 2. Exact match majority check
    counts = Counter(cleaned_plates)
    most_common_plate, freq = counts.most_common(1)[0]
    if freq >= (len(cleaned_plates) / 2):
        matched_common = find_matching_registered_vehicle(most_common_plate, organization=organization)
        return matched_common if matched_common else most_common_plate

    # 3. Position-wise majority vote across equal-length results
    lengths = [len(p) for p in cleaned_plates]
    target_len = Counter(lengths).most_common(1)[0][0]
    filtered_plates = [p for p in cleaned_plates if len(p) == target_len]

    if filtered_plates:
        resolved_chars = []
        for i in range(target_len):
            col_chars = [p[i] for p in filtered_plates]
            winning_char = Counter(col_chars).most_common(1)[0][0]
            resolved_chars.append(winning_char)
        candidate_resolved = "".join(resolved_chars)
        matched_reg = find_matching_registered_vehicle(candidate_resolved, organization=organization)
        if matched_reg:
            return matched_reg
        sanitized_resolved = sanitize_indian_plate(candidate_resolved)
        return sanitized_resolved if sanitized_resolved != "UNKNOWN" else candidate_resolved

    matched_fallback = find_matching_registered_vehicle(most_common_plate, organization=organization)
    return matched_fallback if matched_fallback else most_common_plate


# ── Violation Logging ───────────────────────────────────────────────────

def _log_violation(plate_text, proof_frame, source_identifier, organization=None):
    """
    Saves a proof image and logs the violation to the database.
    Matches the plate to a registered vehicle or logs as anonymous.
    Enforces cooldown and duplicate prevention.
    Associates the violation with the originating organization.
    """
    if is_on_cooldown(plate_text):
        print(f"[COOLDOWN ACTIVE] Plate '{plate_text}' is currently on cooldown. Suppressing duplicate write.")
        return None

    PLATE_COOLDOWN_CACHE[plate_text] = time.time()

    # Encode proof image
    rgb_frame = cv2.cvtColor(proof_frame, cv2.COLOR_BGR2RGB)
    pil_img = Image.fromarray(rgb_frame)
    buffer = BytesIO()
    pil_img.save(buffer, format="JPEG", quality=90)

    filename = f"proof_{plate_text}_{int(timezone.now().timestamp())}.jpg"
    content_file = ContentFile(buffer.getvalue(), name=filename)

    # DB lookup: strictly scoped to the active organization
    if organization:
        vehicle = Vehicle.objects.filter(plate_number__iexact=plate_text, organization=organization).first()
    else:
        vehicle = Vehicle.objects.filter(plate_number__iexact=plate_text).first()

    if vehicle:
        offence = process_violation(vehicle=vehicle, proof_image=content_file, organization=organization)
        print(f"[REGISTERED VIOLATION] Logged Offence for Plate: {plate_text} (ID: {offence.id if offence else 'N/A'}) (Org: {organization.name if organization else 'Default'})")
        return offence
    else:
        anon = log_anonymous_violation(plate_number=plate_text, proof_image=content_file, source=source_identifier, organization=organization)
        print(f"[ANONYMOUS VIOLATION] Logged Unregistered Plate: {plate_text} (ID: {anon.id if anon else 'N/A'}) (Org: {organization.name if organization else 'Default'})")
        return anon


# ── Single Frame Processing (Legacy helper) ─────────────────────────────

def process_frame_for_violations(frame, source_identifier="Live Stream"):
    """
    Processes a single frame through the helmet detection pipeline.
    """
    detector = get_detector()
    is_violation, quality_score, plate_crop = detector.evaluate_frame_quality(frame)

    if not is_violation or plate_crop is None:
        return None

    plate_text = detector.run_ocr_on_enhanced_plate(plate_crop)
    if plate_text and plate_text != "UNKNOWN" and not is_on_cooldown(plate_text):
        return _log_violation(plate_text, frame, source_identifier)
    return None


# ── Batch Video Processing (used by upload_video_view) ──────────────────

def run_video_detection(video_source=0, max_best_frames=5, organization=None):
    """
    Processes a video file for helmet violations:
      1. Evaluates frames using YOLO to detect non-helmet riders and license plates.
      2. Calculates quality score (plate_area * sharpness) for each candidate frame.
      3. Chooses the BEST 5 FRAMES with highest quality scores.
      4. Runs OCR (text detection) ONLY on these best 5 frames.
      5. Performs temporal voting to accurately determine the license plate.
      6. Saves ONLY ONE record to the database for this video (preventing duplicate records).
      7. Associates the record with the specified organization.
    """
    if isinstance(video_source, str) and video_source.isdigit():
        video_source = int(video_source)

    source_identifier = os.path.basename(str(video_source)) if isinstance(video_source, str) else f"Video Source {video_source}"

    cap = cv2.VideoCapture(video_source)
    if not cap.isOpened():
        print(f"[ERROR] Cannot open video source: {video_source}")
        return None

    detector = get_detector()
    candidate_frames = []  # list of dicts: {'score': float, 'crop': ndarray, 'frame': ndarray}
    frame_count = 0

    print(f"\n[AI ENGINE] Processing video: '{source_identifier}' (Org: {organization.name if organization else 'Default'})")

    while cap.isOpened():
        ret, frame = cap.read()
        if not ret:
            break

        frame_count += 1
        # Evaluate every 2nd frame to ensure speed while maintaining high coverage
        if frame_count % 2 != 0:
            continue

        clean_frame = frame.copy()

        # evaluate_frame_quality returns:
        #   is_violation (bool): Non-helmet detected without Helmet, and plate box exists
        #   quality_score (float): sharpness * area score for the plate crop
        #   plate_crop (ndarray or None): cropped plate region
        is_violation, quality_score, plate_crop = detector.evaluate_frame_quality(clean_frame)

        if is_violation and plate_crop is not None and plate_crop.size > 0 and quality_score > 0:
            candidate_frames.append({
                'frame_idx': frame_count,
                'score': quality_score,
                'crop': plate_crop.copy(),
                'frame': clean_frame
            })

    cap.release()
    print(f"[AI ENGINE] Video scanning finished. Total frames: {frame_count}. Violation candidates found: {len(candidate_frames)}")

    if not candidate_frames:
        print(f"[AI ENGINE] No helmet violations detected in video: '{source_identifier}'")
        return None

    # Step 1: Select the BEST 5 FRAMES by quality score (plate area * sharpness)
    candidate_frames.sort(key=lambda c: c['score'], reverse=True)
    best_5_candidates = candidate_frames[:max_best_frames]
    quality_summary = [round(c['score'], 1) for c in best_5_candidates]
    print(f"[AI ENGINE] Selected top {len(best_5_candidates)} best frames for text detection (Quality scores: {quality_summary})")

    # Step 2: Run OCR (text detection) ONLY on these best 5 frames
    ocr_results = []
    for idx, cand in enumerate(best_5_candidates, 1):
        plate_text = detector.run_ocr_on_enhanced_plate(cand['crop'])
        print(f"  └─ Best Frame #{idx} (Quality: {cand['score']:.1f}) -> OCR Output: '{plate_text}'")
        if plate_text and plate_text != "UNKNOWN":
            ocr_results.append(plate_text)

    # Step 3: Temporal Majority Voting across the 5 frames (scoped to org)
    final_plate = perform_temporal_voting(ocr_results, organization=organization)
    print(f"[AI ENGINE] Resolved Plate from Best Frames: '{final_plate}'")

    # Step 4: Pick highest quality frame as proof image
    best_proof_frame = best_5_candidates[0]['frame']

    # Step 5: Save ONLY ONE record to database linked to this organization
    record = None
    if final_plate and final_plate != "UNKNOWN":
        record = _log_violation(final_plate, best_proof_frame, source_identifier, organization=organization)
    else:
        record = _log_violation("UNKNOWN", best_proof_frame, source_identifier, organization=organization)

    print(f"[AI ENGINE] Saved ONLY ONE record to database for video '{source_identifier}'. Result ID: {getattr(record, 'id', 'N/A')}\n")
    return record


# ── Live Stream Generator (used by video_feed view) ─────────────────────

def generate_live_stream(video_source=0, max_voting_frames=5, organization=None):
    """
    Yields MJPEG frames for StreamingHttpResponse.
    Runs helmet violation detection on each frame and overlays bounding boxes.
    Buffers candidate frames during an incident and selects the top 5 best frames
    for OCR text detection, logging strictly ONE violation record per incident
    associated with the current organization.
    """
    detector = get_detector()

    if isinstance(video_source, str) and video_source.isdigit():
        video_source = int(video_source)

    source_identifier = os.path.basename(str(video_source)) if isinstance(video_source, str) and os.path.exists(video_source) else "Live Stream"

    cap = cv2.VideoCapture(video_source)

    # Incident aggregation state
    in_incident = False
    incident_last_seen = 0
    top_candidates = []  # list of tuples: (quality_score, plate_crop, clean_frame)
    cached_plate_overlay = None

    def flush_incident():
        nonlocal top_candidates, in_incident, cached_plate_overlay
        if not top_candidates:
            in_incident = False
            return

        # Choose best 5 frames by quality score
        top_candidates.sort(key=lambda x: x[0], reverse=True)
        best_5 = top_candidates[:max_voting_frames]

        ocr_results = []
        for score, crop, _ in best_5:
            pt = detector.run_ocr_on_enhanced_plate(crop)
            if pt and pt != "UNKNOWN":
                ocr_results.append(pt)

        final_plate = perform_temporal_voting(ocr_results, organization=organization)
        best_frame = best_5[0][2]

        if final_plate and final_plate != "UNKNOWN" and not is_on_cooldown(final_plate):
            _log_violation(final_plate, best_frame, source_identifier, organization=organization)
            cached_plate_overlay = final_plate

        top_candidates = []
        in_incident = False

    while cap.isOpened():
        ret, frame = cap.read()
        if not ret:
            break

        clean_frame = frame.copy()
        current_time = time.time()

        # Full YOLO pass and spatial evaluation
        if detector.model is not None:
            is_violation, quality_score, plate_crop = detector.evaluate_frame_quality(clean_frame)
            results = detector.model(clean_frame, conf=0.20, verbose=False)

            if is_violation and plate_crop is not None and plate_crop.size > 0:
                if not in_incident:
                    in_incident = True
                    top_candidates = []

                incident_last_seen = current_time
                top_candidates.append((quality_score, plate_crop.copy(), clean_frame.copy()))
                top_candidates.sort(key=lambda x: x[0], reverse=True)
                if len(top_candidates) > 10:
                    top_candidates = top_candidates[:10]
            else:
                # If violation ended (no violation detected for 2.5s), finalize incident
                if in_incident and (current_time - incident_last_seen > 2.5):
                    flush_incident()

            # ── Draw color-coded overlays on display frame ──────────────────────
            for res in results:
                for box in res.boxes:
                    cls_id = int(box.cls[0])
                    label = detector.model.names[cls_id].lower().strip()
                    confidence = float(box.conf[0])
                    x1, y1, x2, y2 = map(int, box.xyxy[0])

                    if any(term in label for term in ["non-helmet", "non_helmet", "without", "no_helmet", "bare"]):
                        color = (0, 0, 255)  # Red for non-helmet violator
                    elif "helmet" in label:
                        color = (0, 255, 0)  # Green for compliant helmet
                    elif any(term in label for term in ["plate", "licence", "license", "np", "number"]):
                        color = (255, 191, 0)  # Sky Blue / Gold for license plate
                    else:
                        color = (200, 200, 200)

                    cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)

                    display_text = f"{label} {confidence:.2f}"
                    if cached_plate_overlay and any(term in label for term in ["plate", "licence", "license"]):
                        display_text += f" | {cached_plate_overlay}"

                    cv2.putText(frame, display_text, (x1, max(y1 - 10, 20)),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 2)

        # Encode frame as JPEG for streaming
        _, jpeg = cv2.imencode('.jpg', frame)
        yield (b'--frame\r\n'
               b'Content-Type: image/jpeg\r\n\r\n' + jpeg.tobytes() + b'\r\n')

    # Flush remaining incident when stream ends
    if in_incident and top_candidates:
        flush_incident()

    cap.release()