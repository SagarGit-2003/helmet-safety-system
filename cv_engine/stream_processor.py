import cv2
import os
from collections import Counter
from datetime import timedelta
# pyrefly: ignore[missing-import]
from django.utils import timezone
# pyrefly: ignore[missing-import]
from django.core.files.base import ContentFile
from cv_engine.detector import HelmetDetectorService
from violations.models import Offence, AnonymousViolation
from vehicles.models import Vehicle


def perform_temporal_voting(ocr_results):
    """
    Performs majority voting across OCR results from multiple frames.
    Example input: ['GJ06KE4577', 'GJ06KE4571', 'GJ06KE4577']
    Output: 'GJ06KE4577'
    """
    valid_plates = [p for p in ocr_results if p != "UNKNOWN"]
    if not valid_plates:
        return "UNKNOWN"

    # 1. Exact match majority check
    counts = Counter(valid_plates)
    most_common_plate, freq = counts.most_common(1)[0]
    if freq >= (len(valid_plates) / 2):
        return most_common_plate

    # 2. Position-wise majority vote across equal-length results
    lengths = [len(p) for p in valid_plates]
    target_len = Counter(lengths).most_common(1)[0][0]
    filtered_plates = [p for p in valid_plates if len(p) == target_len]

    resolved_chars = []
    for i in range(target_len):
        position_chars = [p[i] for p in filtered_plates]
        winning_char = Counter(position_chars).most_common(1)[0][0]
        resolved_chars.append(winning_char)

    return "".join(resolved_chars)


def process_video_stream(video_source_path, organization, frame_skip=5, incident_cooldown_sec=6.0, max_voting_frames=5):
    print(f"[STREAM ENGINE] Opening video source: {video_source_path}")
    detector = HelmetDetectorService()
    cap = cv2.VideoCapture(video_source_path)

    if not cap.isOpened():
        print(f"[ERROR] Unable to open video: {video_source_path}")
        return False

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    frame_count = 0
    violations_created = 0

    # Incident Tracking State
    in_violation_event = False
    event_start_time = 0
    
    # Candidate Buffers
    best_frame = None
    highest_quality_score = -1.0
    top_crops_buffer = []  # List of tuples: (quality_score, plate_crop)

    def save_incident(frame_to_save, crop_buffer):
        nonlocal violations_created
        if frame_to_save is None or not crop_buffer:
            return

        # STEP 1: Run OCR on top N frames collected during the event
        ocr_results = []
        for _, crop in crop_buffer:
            plate_text = detector.run_ocr_on_enhanced_plate(crop)
            if plate_text != "UNKNOWN":
                ocr_results.append(plate_text)

        # STEP 2: Temporal Majority Voting
        final_plate_text = perform_temporal_voting(ocr_results)
        print(f"\n============================================================")
        print(f" [TEMPORAL VOTING SAMPLES] : {ocr_results}")
        print(f" [RESOLVED FINAL PLATE]   : '{final_plate_text}'")
        print(f"============================================================\n")

        # Encode full proof image frame
        _, buffer = cv2.imencode('.jpg', frame_to_save)
        content_file = ContentFile(buffer.tobytes(), name=f"proof_{organization.id}_{frame_count}.jpg")

        # Database matching
        vehicle_obj = None
        if final_plate_text != "UNKNOWN":
            vehicle_obj = Vehicle.objects.filter(plate_number__iexact=final_plate_text).first()

        if vehicle_obj:
            user = vehicle_obj.user
            prev_offences = Offence.objects.filter(user=user).count() + 1
            fine_amount = 0.0 if prev_offences <= 2 else (300.0 + (prev_offences - 3) * 150.0)
            status = 'WARNING_1' if prev_offences == 1 else ('WARNING_2' if prev_offences == 2 else 'UNPAID')
            due_date = timezone.now().date() + timedelta(days=10)

            Offence.objects.create(
                user=user, vehicle=vehicle_obj, offence_number=prev_offences,
                fine_amount=fine_amount, status=status, due_date=due_date, proof_image=content_file,
                organization=organization
            )
            print(f"[OFFENCE LOGGED] User: {user.username} | Plate: {final_plate_text}")
        else:
            AnonymousViolation.objects.create(
                plate_number=final_plate_text, proof_image=content_file, source=f"Org Feed: {organization.name}",
                organization=organization
            )
            print(f"[ANONYMOUS VIOLATION LOGGED] Plate: {final_plate_text}")

        violations_created += 1

    # Main Video Processing Loop
    while cap.isOpened():
        ret, frame = cap.read()
        if not ret:
            break

        frame_count += 1
        if frame_count % frame_skip != 0:
            continue

        current_time_sec = frame_count / fps

        # Evaluate current frame
        has_violation, score, plate_crop = detector.evaluate_frame_quality(frame)

        if in_violation_event:
            if (current_time_sec - event_start_time) < incident_cooldown_sec:
                if has_violation and plate_crop is not None:
                    # Update best full-frame image
                    if score > highest_quality_score:
                        highest_quality_score = score
                        best_frame = frame.copy()

                    # Add crop to top-N buffer (keep top 5 highest quality scores)
                    top_crops_buffer.append((score, plate_crop.copy()))
                    top_crops_buffer = sorted(top_crops_buffer, key=lambda x: x[0], reverse=True)[:max_voting_frames]
            else:
                # Event finished -> Run Temporal Voting & Log Incident
                save_incident(best_frame, top_crops_buffer)
                in_violation_event = False
                best_frame = None
                top_crops_buffer = []
                highest_quality_score = -1.0

        if not in_violation_event and has_violation and plate_crop is not None:
            in_violation_event = True
            event_start_time = current_time_sec
            highest_quality_score = score
            best_frame = frame.copy()
            top_crops_buffer = [(score, plate_crop.copy())]

    # Flush active event if video ends during an incident
    if in_violation_event and best_frame is not None:
        save_incident(best_frame, top_crops_buffer)

    cap.release()
    print(f"[STREAM COMPLETE] Logged {violations_created} incident(s).")
    return True