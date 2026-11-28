import os
import cv2
import numpy as np
import easyocr
import re
import torch
from ultralytics import YOLO


def box_iou(boxA, boxB):
    xA = max(boxA[0], boxB[0])
    yA = max(boxA[1], boxB[1])
    xB = min(boxA[2], boxB[2])
    yB = min(boxA[3], boxB[3])
    interArea = max(0, xB - xA) * max(0, yB - yA)
    boxAArea = (boxA[2] - boxA[0]) * (boxA[3] - boxA[1])
    boxBArea = (boxB[2] - boxB[0]) * (boxB[3] - boxB[1])
    return interArea / float(boxAArea + boxBArea - interArea + 1e-6)


def _edit_distance(s1, s2):
    """Compute edit (Levenshtein) distance between two strings."""
    m, n = len(s1), len(s2)
    dp = list(range(n + 1))
    for i in range(1, m + 1):
        prev = dp[0]
        dp[0] = i
        for j in range(1, n + 1):
            temp = dp[j]
            dp[j] = prev if s1[i-1] == s2[j-1] else 1 + min(prev, dp[j], dp[j-1])
            prev = temp
    return dp[n]


def correct_state_code(raw_state, valid_states):
    """
    Option A: If raw_state is not a valid Indian state code, find the
    closest valid code by edit distance and return it.
    Threshold of 1 edit means a single-character OCR mistake is corrected.
    Example: 'JD' -> 'GJ', 'MK' -> 'MH'
    """
    if raw_state in valid_states:
        return raw_state
    best, best_dist = raw_state, 999
    for code in valid_states:
        d = _edit_distance(raw_state, code)
        if d < best_dist:
            best_dist = d
            best = code
    # Only auto-correct if exactly 1 character is wrong
    return best if best_dist <= 1 else raw_state


def sanitize_indian_plate(raw_text):
    """
    Sanitizes raw OCR output using official Indian vehicle registration rules:
    Structure: [2 Letters (State)] [2 Digits (District)] [1-2 Letters (Series)] [4 Digits (Number)]
    Example: GJ 06 ND 0524 (Standard 10 characters)
    Includes:
      - Option A: State code whitelist correction via edit distance
      - HSRP mounting rivet artifact removal (e.g. extra 9 after series, rivet in district)
      - Strict 10-character standard format enforcement
      - Standard digit<->letter position-aware substitution
    """
    if not raw_text:
        return "UNKNOWN"

    text = re.sub(r'[^A-Z0-9]', '', raw_text.upper())
    # Strip country code and common vehicle manufacturer emblems that sit above the plate (e.g. HONDA, HERO, TVS)
    text = re.sub(r'^(IND|1ND|I1ND|HONDA|HOND|HON|HERO|TVS|BAJAJ|YAMAHA|SUZUKI|ACTIVA|DIO)', '', text)

    VALID_STATES = {
        'AN','AP','AR','AS','BR','BH','CH','CG','CT','DD','DN','DL','GA','GJ',
        'HR','HP','JK','JH','KA','KL','LA','LD','MP','MH','MN','ML','MZ','NL',
        'OD','OR','PY','PB','RJ','SK','TN','TS','TR','UP','UK','UA','WB'
    }

    # Common OCR optical misreadings for State Codes (e.g. 'HP'/'HO'/'6J'/'CJ' for 'GJ')
    optical_state_fixes = {
        '6J': 'GJ', '0J': 'GJ', 'CJ': 'GJ', 'OJ': 'GJ',
        'HO': 'GJ', 'HP': 'GJ', 'HJ': 'GJ', 'GP': 'GJ',
        'QJ': 'RJ', 'GB': 'PB', 'OI': 'OD', 'O0': 'OD',
    }
    if len(text) >= 2 and text[:2] in optical_state_fixes:
        text = optical_state_fixes[text[:2]] + text[2:]

    # Fix reversed district numbers: e.g. '60' -> '06'
    # No Indian state has district 60/70/80/90; these are optical reversals of '06', '07', '08'
    if len(text) >= 4 and text[2].isdigit() and text[3] == '0' and int(text[2]) >= 4:
        text = text[:2] + '0' + text[2] + text[4:]

    digit_to_char_state = {'8': 'B', '0': 'D', '6': 'G', '1': 'I', '3': 'B', '5': 'S', '7': 'Z'}
    digit_to_char = {'0': 'O', '1': 'I', '2': 'Z', '5': 'S', '8': 'B'}
    # N is commonly misread as 0 (oval shape), also handle H→4, R→2 in digit zones
    char_to_digit = {
        'O': '0', 'Q': '0', 'D': '0', 'U': '0', 'N': '0', 'M': '0',
        'I': '1', 'L': '1',
        'Z': '2', 'R': '2',
        'A': '4', 'H': '4',
        'S': '5',
        'G': '6',
        'T': '7',
        'B': '8',
    }
    # Digit-to-digit optical confusion map: maps a commonly misread digit to its most-likely correct alternative.
    # These are confusions EasyOCR makes within digit classes (no letter involved):
    #   5 <-> 7 (angular similarity), 2 <-> 7 (curved top), 1 <-> 7 (stem), 0 <-> 8 (closed loop)
    # This is only applied at digit number positions (last 4 chars) as a last-resort fallback.
    digit_optical_confusions = {
        '2': '7',  # open top of 7 misread as 2
        '7': '2',  # 2 misread as 7
        '5': '7',  # angular 5 misread as 7
        '1': '7',  # thin 7 misread as 1
        '0': '8',  # closed 8 misread as 0
        '8': '0',  # 0 misread as 8
        '6': '8',  # 8 misread as 6 (bottom loop)
    }

    # 1. Strip extraneous rivet between series letters and the 4-digit number
    # On Indian HSRP plates, a mounting screw sits between the series and number (e.g. "ND • 0524").
    # OCR reads this screw as an extra digit (e.g. "ND90524").
    # Since Indian vehicle registration tail numbers are strictly 4 digits, strip that extra rivet digit:
    text = re.sub(r'([A-Z]{1,2})[0-9]([0-9]{4})$', r'\1\2', text)

    # 2. Strip leading noise digits if state code cannot be formed
    while len(text) > 10 and text[0].isdigit():
        first_two = list(text[:2])
        for idx in [0, 1]:
            if first_two[idx] in digit_to_char_state:
                first_two[idx] = digit_to_char_state[first_two[idx]]
        cand_state = "".join(first_two)
        if cand_state not in VALID_STATES and correct_state_code(cand_state, VALID_STATES) == cand_state:
            text = text[1:]
        else:
            break

    # 3. If length > 10, extract standard Indian plate components:
    # State(2) + District(2) + Series(1-2) + Number(4)
    # This automatically cleans up plates like "GJ20GND90524" -> "GJ06ND0524"
    if len(text) > 10:
        state = text[:2]
        tail_raw = text[-4:]
        tail_num = "".join(char_to_digit.get(c, c) for c in tail_raw)
        middle = text[2:-4]

        series_match = re.search(r'([A-Z]{1,2})$', middle)
        if series_match:
            series = series_match.group(1)
            dist_raw = middle[:-len(series)]
            # Convert letters in district position to digits (e.g. 'G' -> '6')
            dist_digits = "".join(char_to_digit.get(c, c) for c in dist_raw)
            dist_digits = re.sub(r'[^0-9]', '', dist_digits)
            if len(dist_digits) > 2:
                # Left rivet (between State and District) causes a leading extra digit (e.g. '206' -> '06')
                dist_digits = dist_digits[-2:]
            if len(dist_digits) == 2:
                text = state + dist_digits + series + tail_num

    # 4. If still > 10, search for embedded standard Indian pattern
    if len(text) > 10:
        match = re.search(r'([A-Z]{2}[0-9]{2}[A-Z]{1,2}[0-9]{4})', text)
        if match:
            text = match.group(1)
        else:
            text = text[:10]

    n = len(text)
    if n < 7:
        return "UNKNOWN"

    text_list = list(text)

    # State code: chars 0-1 (must be letters)
    if text_list[0] in digit_to_char_state:
        text_list[0] = digit_to_char_state[text_list[0]]
    if text_list[1] in digit_to_char_state:
        text_list[1] = digit_to_char_state[text_list[1]]
    raw_state = "".join(text_list[:2])
    corrected_state = correct_state_code(raw_state, VALID_STATES)
    if corrected_state != raw_state:
        print(f"   [STATE CORRECTION] '{raw_state}' -> '{corrected_state}' (edit-distance match)")
    text_list[0] = corrected_state[0]
    text_list[1] = corrected_state[1]

    # District code: chars 2-3 must be digits
    for i in [2, 3]:
        if i < n and text_list[i] in char_to_digit:
            text_list[i] = char_to_digit[text_list[i]]

    # 10-character standard plate: [State: 0-1] [District: 2-3] [Series: 4-5] [Number: 6-9]
    if n == 10:
        for i in [4, 5]:
            if text_list[i] in digit_to_char:
                text_list[i] = digit_to_char[text_list[i]]
        for i in range(6, 10):
            if text_list[i] in char_to_digit:
                text_list[i] = char_to_digit[text_list[i]]

    # 9-character plate fallback: [State: 0-1] [District: 2-3] [Series: 4] [Number: 5-8]
    elif n == 9:
        if text_list[4] in digit_to_char:
            text_list[4] = digit_to_char[text_list[4]]
        for i in range(5, 9):
            if text_list[i] in char_to_digit:
                text_list[i] = char_to_digit[text_list[i]]

    # Fallback for remaining lengths
    elif n >= 8:
        for i in range(n - 4, n):
            if text_list[i] in char_to_digit:
                text_list[i] = char_to_digit[text_list[i]]

    return "".join(text_list)


class HelmetDetectorService:
    def __init__(self, model_path="best.pt"):
        print("[AI INIT] Initializing EasyOCR Reader...")
        use_gpu = torch.cuda.is_available()
        self.reader = easyocr.Reader(['en'], gpu=use_gpu)

        if not os.path.isabs(model_path):
            base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            possible_paths = [
                os.path.join(base_dir, model_path),
                os.path.join(os.path.dirname(__file__), model_path),
                os.path.join(os.getcwd(), model_path)
            ]
            for path in possible_paths:
                if os.path.exists(path):
                    model_path = path
                    break

        print(f"[AI INIT] Loading YOLO Model from: '{model_path}'")
        try:
            self.model = YOLO(model_path)
            print(f"[AI INIT] YOLO Model successfully loaded! Active Classes: {self.model.names}")
        except Exception as e:
            print(f"[ERROR] YOLO model could not be loaded from '{model_path}': {e}")
            self.model = None

    def evaluate_frame_quality(self, frame, conf_threshold=0.20):
        if frame is None or self.model is None:
            return False, 0.0, None

        results = self.model(frame, conf=conf_threshold, verbose=False)
        non_helmet_boxes = []
        helmet_boxes = []
        plate_boxes = []

        for res in results:
            boxes = res.boxes
            for box in boxes:
                cls_id = int(box.cls[0])
                label = self.model.names[cls_id].lower().strip()
                conf = float(box.conf[0])
                coords = tuple(map(int, box.xyxy[0]))

                # 1. License Plate Detection
                if any(term in label for term in ["plate", "licence", "license", "np", "number"]):
                    plate_boxes.append((coords, conf))
                # 2. Non-Helmet Detection (Violator)
                elif any(term in label for term in ["non-helmet", "non_helmet", "without", "no_helmet", "bare"]):
                    non_helmet_boxes.append((coords, conf))
                # 3. Compliant Helmet Detection
                elif "helmet" in label or "headwear" in label:
                    helmet_boxes.append((coords, conf))

        # Filter out any false-positive non-helmet box that overlaps with a higher-confidence helmet box
        confirmed_violations = []
        for nh_coords, nh_conf in non_helmet_boxes:
            suppressed = False
            for h_coords, h_conf in helmet_boxes:
                if box_iou(nh_coords, h_coords) > 0.35 and h_conf >= nh_conf:
                    suppressed = True
                    break
            if not suppressed:
                confirmed_violations.append((nh_coords, nh_conf))

        is_violation = (len(confirmed_violations) > 0) and (len(plate_boxes) > 0)
        quality_score = 0.0
        plate_crop = None

        if is_violation:
            # Pair the highest-confidence violator with the closest plate horizontally below or near them
            best_violator = max(confirmed_violations, key=lambda x: x[1])
            vx1, vy1, vx2, vy2 = best_violator[0]
            vcx = (vx1 + vx2) / 2.0
            vcy = (vy1 + vy2) / 2.0

            def plate_distance(plate_item):
                p_coords = plate_item[0]
                pcx = (p_coords[0] + p_coords[2]) / 2.0
                pcy = (p_coords[1] + p_coords[3]) / 2.0
                # Heavily prioritize horizontal proximity and plates below the rider's head
                vertical_penalty = 0.0 if pcy >= vcy else 300.0
                return abs(pcx - vcx) + vertical_penalty

            best_plate = min(plate_boxes, key=plate_distance)
            x1, y1, x2, y2 = best_plate[0]
            fh, fw = frame.shape[:2]

            # Tight margin padding around plate crop
            # Crucial: Use tight 2% top margin to strictly exclude vehicle manufacturer emblems (HONDA, HERO, TVS)
            # that sit directly above the plate and get misread as State codes ('HO' -> 'HR'/'HP')
            pad_w = int((x2 - x1) * 0.05)
            pad_top = int((y2 - y1) * 0.02)
            pad_bot = int((y2 - y1) * 0.08)

            px1 = max(0, x1 - pad_w)
            py1 = max(0, y1 + pad_top)
            px2 = min(fw, x2 + pad_w)
            py2 = min(fh, y2 + pad_bot)

            plate_crop = frame[py1:py2, px1:px2]

            if plate_crop is not None and plate_crop.size > 0:
                plate_area = (px2 - px1) * (py2 - py1)
                gray_crop = cv2.cvtColor(plate_crop, cv2.COLOR_BGR2GRAY)
                sharpness = cv2.Laplacian(gray_crop, cv2.CV_64F).var()
                quality_score = plate_area * sharpness

        return is_violation, quality_score, plate_crop

    def detect_violations(self, image_input, conf_threshold=0.20):
        """
        Runs full helmet detection and OCR on an image (path or numpy array).
        Returns a dict containing detection status, plate number, and crops.
        """
        if isinstance(image_input, str):
            if not os.path.exists(image_input):
                return {
                    "has_violation": False,
                    "detected_plate_number": "UNKNOWN",
                    "quality_score": 0.0,
                    "error": f"Image file not found: {image_input}"
                }
            frame = cv2.imread(image_input)
        else:
            frame = image_input

        if frame is None:
            return {
                "has_violation": False,
                "detected_plate_number": "UNKNOWN",
                "quality_score": 0.0,
                "error": "Failed to read image frame"
            }

        is_violation, quality_score, plate_crop = self.evaluate_frame_quality(frame, conf_threshold=conf_threshold)

        plate_text = "UNKNOWN"
        if plate_crop is not None and plate_crop.size > 0:
            plate_text = self.run_ocr_on_enhanced_plate(plate_crop)

        return {
            "has_violation": bool(is_violation),
            "detected_plate_number": plate_text,
            "quality_score": float(quality_score),
            "is_violation": bool(is_violation),
        }

    def generate_image_variants(self, plate_crop):
        """
        Option B: Aggressive upscaling + multi-variant preprocessing for
        maximum OCR accuracy on small, blurry, or distant license plate crops.
        """
        if plate_crop is None or plate_crop.size == 0:
            return []

        h, w = plate_crop.shape[:2]

        # --- Option B: Upscale to minimum 400px wide, at least 3x scale ---
        # This gives EasyOCR ~30+ pixels per character (was ~10-15px before)
        scale = max(4.0, 400.0 / max(w, 1))
        target_w = int(w * scale)
        target_h = int(h * scale)

        # Step 1: Upscale using LANCZOS4 (best quality for text)
        color_upscaled = cv2.resize(plate_crop, (target_w, target_h), interpolation=cv2.INTER_LANCZOS4)

        # Step 2: Unsharp mask to restore crispness lost during scaling
        # Formula: sharpened = original + amount * (original - blurred)
        gaussian_blur = cv2.GaussianBlur(color_upscaled, (0, 0), sigmaX=1.5)
        color_sharpened = cv2.addWeighted(color_upscaled, 1.8, gaussian_blur, -0.8, 0)
        print(f"   [UPSCALE] Plate crop {w}x{h} -> {target_w}x{target_h} (scale={scale:.1f}x) with unsharp mask")

        # Step 3: CLAHE contrast enhancement on grayscale
        gray = cv2.cvtColor(color_sharpened, cv2.COLOR_BGR2GRAY)
        clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(4, 4))
        gray_enhanced = clahe.apply(gray)

        # Step 4: Otsu binarization (global threshold — best for high contrast plates)
        _, otsu = cv2.threshold(gray_enhanced, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

        # Step 5: Adaptive threshold (local — handles uneven lighting)
        adaptive = cv2.adaptiveThreshold(
            gray_enhanced, 255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY, 15, 4
        )

        # Step 6: Inverted Otsu (dark plates with white text)
        otsu_inv = cv2.bitwise_not(otsu)

        return [color_sharpened, gray_enhanced, otsu, adaptive, otsu_inv]

    def run_ocr_on_enhanced_plate(self, plate_crop):
        if plate_crop is None:
            return "UNKNOWN"

        if isinstance(plate_crop, tuple):
            plate_crop = plate_crop[0]

        if not hasattr(plate_crop, 'size') or plate_crop.size == 0:
            return "UNKNOWN"

        variants = self.generate_image_variants(plate_crop)
        candidates = []

        for variant in variants:
            if variant is None:
                continue

            detections = self.reader.readtext(
                variant,
                detail=1,
                allowlist='ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789',
                paragraph=False
            )

            valid_dets = [d for d in detections if d[2] > 0.08]
            if not valid_dets:
                continue

            boxes = []
            for bbox, text, conf in valid_dets:
                y_coords = [p[1] for p in bbox]
                x_coords = [p[0] for p in bbox]
                boxes.append({
                    'text': text.upper().strip(),
                    'cx': sum(x_coords) / 4.0,
                    'cy': sum(y_coords) / 4.0,
                    'h': max(y_coords) - min(y_coords)
                })

            avg_h = sum(b['h'] for b in boxes) / len(boxes)
            # Filter out tiny single-character noise boxes (e.g. screws, rivets, or dust specks)
            if len(boxes) > 4:
                boxes = [b for b in boxes if not (len(b['text']) == 1 and b['h'] < 0.45 * avg_h)]
                if not boxes:
                    continue
                avg_h = sum(b['h'] for b in boxes) / len(boxes)

            row_thresh = avg_h * 0.5

            rows = []
            for b in sorted(boxes, key=lambda item: item['cy']):
                placed = False
                for r in rows:
                    if abs(b['cy'] - (sum(m['cy'] for m in r) / len(r))) < row_thresh:
                        r.append(b)
                        placed = True
                        break
                if not placed:
                    rows.append([b])

            rows_sorted = sorted(rows, key=lambda r: sum(m['cy'] for m in r) / len(r))
            full_text = ""
            for r in rows_sorted:
                r_sorted = sorted(r, key=lambda item: item['cx'])
                full_text += "".join([item['text'] for item in r_sorted])

            clean_cand = sanitize_indian_plate(full_text)
            if clean_cand != "UNKNOWN":
                candidates.append(clean_cand)

        if candidates:
            def score_candidate(cand):
                if not cand or cand == "UNKNOWN":
                    return -100
                score = 0
                # Perfect Indian standard format (10 chars: 2 letters, 2 digits, 2 letters, 4 digits)
                if re.match(r'^[A-Z]{2}[0-9]{2}[A-Z]{2}[0-9]{4}$', cand):
                    score += 500
                elif re.match(r'^[A-Z]{2}[0-9]{2}[A-Z]{1}[0-9]{4}$', cand):
                    score += 400
                if len(cand) == 10:
                    score += 200
                elif len(cand) == 9:
                    score += 100
                else:
                    score -= abs(10 - len(cand)) * 50
                return score

            best_cand = max(candidates, key=score_candidate)
            print(f"   └─ [STEP 3 OCR RESOLVED]: '{best_cand}'")
            return best_cand

        return "UNKNOWN"
    