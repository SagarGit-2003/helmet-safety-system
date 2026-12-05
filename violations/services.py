import re
from datetime import timedelta
from django.utils import timezone
from .models import AnonymousViolation, AnonymousRider


def _edit_distance(s1, s2):
    """Compute Levenshtein edit distance between two strings."""
    m, n = len(s1), len(s2)
    dp = list(range(n + 1))
    for i in range(1, m + 1):
        prev = dp[0]
        dp[0] = i
        for j in range(1, n + 1):
            temp = dp[j]
            dp[j] = prev if s1[i - 1] == s2[j - 1] else 1 + min(prev, dp[j], dp[j - 1])
            prev = temp
    return dp[n]


def find_best_plate_match(plate_candidate, candidate_plates):
    """
    Matches an OCR plate candidate against a list of known plates using:
      1. Exact match (case-insensitive)
      2. High-confidence suffix match (last 6 characters: series + 4 digits)
      3. Overall Levenshtein edit distance <= 2
      4. Single-digit optical confusion correction within edit distance <= 3
    Returns the matching plate string from candidate_plates, or None.
    """
    if not plate_candidate or plate_candidate == "UNKNOWN":
        return None

    clean = re.sub(r'[^A-Z0-9]', '', plate_candidate.upper())
    if not clean or clean == "UNKNOWN":
        return None

    plates = []
    seen = set()
    for p in candidate_plates:
        norm = re.sub(r'[^A-Z0-9]', '', (p or '').upper())
        if norm and norm != "UNKNOWN" and norm not in seen:
            seen.add(norm)
            plates.append(norm)

    if not plates:
        return None

    # 1. Exact match
    if clean in seen:
        return clean

    # 2. Suffix match (last 6 characters: series + 4 digits: e.g. "JP2989")
    if len(clean) >= 8:
        suffix = clean[-6:]
        suffix_matches = [p for p in plates if p.endswith(suffix)]
        if len(suffix_matches) == 1:
            return suffix_matches[0]
        elif len(suffix_matches) > 1:
            best = min(suffix_matches, key=lambda p: _edit_distance(clean, p))
            if _edit_distance(clean, best) <= 4:
                return best

    # 3. Overall Levenshtein distance <= 2
    close_matches = [p for p in plates if _edit_distance(clean, p) <= 2]
    if close_matches:
        return min(close_matches, key=lambda p: _edit_distance(clean, p))

    # 4. Digit-aware optical confusion correction (fixes 5<->7, 2<->7, N<->0, etc.)
    DIGIT_OPTICAL_CONFUSIONS = {
        '2': '7', '7': '2', '5': '7', '1': '7',
        '0': '8', '8': '0', '6': '8', 'N': '0', 'M': '0',
    }
    for known_plate in plates:
        if abs(len(clean) - len(known_plate)) > 1:
            continue
        if _edit_distance(clean, known_plate) > 3:
            continue
        corrected = list(clean)
        for i, ch in enumerate(corrected):
            if ch in DIGIT_OPTICAL_CONFUSIONS:
                alt = DIGIT_OPTICAL_CONFUSIONS[ch]
                corrected[i] = alt
                if ''.join(corrected) == known_plate:
                    return known_plate
                corrected[i] = ch

    return None


def find_matching_anonymous_rider(plate_candidate, organization=None):
    """
    Matches an OCR plate candidate against saved AnonymousRider profiles
    (both canonical_plate and remembered ocr_aliases), scoped to organization.
    Returns the matching AnonymousRider instance or None.
    """
    if not plate_candidate or plate_candidate == "UNKNOWN":
        return None

    clean = re.sub(r'[^A-Z0-9]', '', plate_candidate.upper())
    if not clean or clean == "UNKNOWN":
        return None

    qs = AnonymousRider.objects.all()
    if organization:
        qs = qs.filter(organization=organization)

    plate_to_rider = {}
    for rider in qs:
        if rider.canonical_plate:
            plate_to_rider.setdefault(rider.canonical_plate, rider)
    for rider in qs:
        for alias in rider.get_aliases():
            plate_to_rider.setdefault(alias, rider)

    matched_key = find_best_plate_match(clean, list(plate_to_rider.keys()))
    if matched_key:
        return plate_to_rider[matched_key]
    return None


def get_anonymous_repetition_info(anon_violation, organization=None):
    """
    Computes how many non-dismissed violations exist for an anonymous violation's rider
    using either their saved AnonymousRider link or similarity matching against
    saved visitors and pending anonymous detections.
    """
    org = anon_violation.organization or organization
    clean_plate = re.sub(r'[^A-Z0-9]', '', (anon_violation.plate_number or '').upper())

    if not clean_plate or clean_plate == 'UNKNOWN':
        return {
            'rider': anon_violation.anonymous_rider,
            'total_count': 1,
            'prior_count': 0,
            'match_type': 'new',
            'suggested_plate': anon_violation.plate_number or 'UNKNOWN',
        }

    base_qs = AnonymousViolation.objects.exclude(status='DISMISSED')
    if org:
        base_qs = base_qs.filter(organization=org)

    # Case 1: Already linked to a saved AnonymousRider
    if anon_violation.anonymous_rider_id:
        rider = anon_violation.anonymous_rider
        total_count = base_qs.filter(anonymous_rider=rider).count()
        total_count = max(total_count, 1 if anon_violation.status != 'DISMISSED' else 0)
        return {
            'rider': rider,
            'total_count': total_count,
            'prior_count': max(0, total_count - 1),
            'match_type': 'saved',
            'suggested_plate': rider.canonical_plate,
        }

    # Case 2: Check similarity against saved AnonymousRiders
    matched_rider = find_matching_anonymous_rider(clean_plate, organization=org)
    if matched_rider:
        known_keys = [matched_rider.canonical_plate] + matched_rider.get_aliases()
        matched_ids = set(base_qs.filter(anonymous_rider=matched_rider).values_list('id', flat=True))
        for other in base_qs.filter(anonymous_rider__isnull=True):
            if other.id == anon_violation.id or find_best_plate_match(other.plate_number, known_keys):
                matched_ids.add(other.id)
        total_count = len(matched_ids)
        return {
            'rider': matched_rider,
            'total_count': total_count,
            'prior_count': max(0, total_count - 1),
            'match_type': 'similarity_rider',
            'suggested_plate': matched_rider.canonical_plate,
        }

    # Case 3: Compare against other unlinked anonymous violations via similarity
    matching_ids = {anon_violation.id}
    for other in base_qs.filter(anonymous_rider__isnull=True).exclude(id=anon_violation.id):
        if find_best_plate_match(other.plate_number, [clean_plate]) or find_best_plate_match(clean_plate, [other.plate_number]):
            matching_ids.add(other.id)

    total_count = len(matching_ids)
    return {
        'rider': None,
        'total_count': total_count,
        'prior_count': max(0, total_count - 1),
        'match_type': 'similarity_unlinked' if total_count > 1 else 'new',
        'suggested_plate': clean_plate,
    }


def process_violation(vehicle, proof_image=None, cooldown_seconds=60, organization=None):
    """
    Processes a registered vehicle helmet violation.
    Includes duplicate suppression to prevent spamming multiple offences
    for the same vehicle within cooldown_seconds.
    Links the violation to the given organization (or rider's profile organization).
    """
    from .models import Offence

    # If organization not explicitly provided, infer from vehicle or rider profile
    if organization is None:
        if vehicle.organization:
            organization = vehicle.organization
        else:
            profile = getattr(vehicle.user, 'user_profile', None)
            organization = profile.organization if profile else None

    # Prevent duplicate offences within cooldown window (per vehicle & organization)
    if cooldown_seconds:
        time_threshold = timezone.now() - timedelta(seconds=cooldown_seconds)
        filter_kwargs = {
            'vehicle': vehicle,
            'created_at__gte': time_threshold
        }
        if organization:
            filter_kwargs['organization'] = organization

        recent_offence = Offence.objects.filter(**filter_kwargs).first()
        if recent_offence:
            print(f"[DUPLICATE SUPPRESSED] Offence already logged recently for vehicle {vehicle.plate_number} (Offence #{recent_offence.id}).")
            return recent_offence

    # Count existing offences for this vehicle
    previous_offences_count = Offence.objects.filter(vehicle=vehicle).count()
    current_offence_number = previous_offences_count + 1

    # Dynamic Penalty Escalation Formula
    if current_offence_number == 1:
        status = 'WARNING_1'
        fine_amount = 0.00
    elif current_offence_number == 2:
        status = 'WARNING_2'
        fine_amount = 0.00
    else:
        status = 'UNPAID'
        # Base fine ₹300 + ₹150 for each offence beyond the 3rd
        fine_amount = 300.00 + ((current_offence_number - 3) * 150.00)

    # Due date is strictly 4 days from violation timestamp
    created_at = timezone.now()
    due_date = (created_at + timedelta(days=4)).date()

    offence = Offence.objects.create(
        user=vehicle.user,
        vehicle=vehicle,
        organization=organization,
        offence_number=current_offence_number,
        status=status,
        fine_amount=fine_amount,
        due_date=due_date,
        proof_image=proof_image
    )
    return offence


def log_anonymous_violation(
    plate_number,
    proof_image,
    source="Live Stream",
    cooldown_seconds=60,
    organization=None,
    raw_ocr_plate=None,
    anonymous_rider=None
):
    """
    Logs an unregistered plate violation.
    Matches against saved AnonymousRider profiles via similarity/aliases if available.
    Includes a cooldown per plate to avoid duplicate database spam.
    Links the anonymous violation to the organization whose stream/video captured it.
    """
    clean_plate = re.sub(r'[^A-Z0-9]', '', plate_number.upper().strip()) if plate_number else "UNKNOWN"
    if not clean_plate:
        clean_plate = "UNKNOWN"
    clean_raw = re.sub(r'[^A-Z0-9]', '', raw_ocr_plate.upper().strip()) if raw_ocr_plate else clean_plate

    if anonymous_rider is None and clean_plate != "UNKNOWN":
        anonymous_rider = find_matching_anonymous_rider(clean_plate, organization=organization)

    if anonymous_rider is not None:
        clean_plate = anonymous_rider.canonical_plate

    if cooldown_seconds:
        time_threshold = timezone.now() - timedelta(seconds=cooldown_seconds)

        filter_kwargs = {
            'plate_number__iexact': clean_plate,
            'detected_at__gte': time_threshold
        }
        if organization:
            filter_kwargs['organization'] = organization

        recent = AnonymousViolation.objects.filter(**filter_kwargs).first()

        if recent:
            print(f"[DUPLICATE SUPPRESSED] Anonymous violation already exists for plate: {clean_plate} at {recent.detected_at}")
            return recent

    violation = AnonymousViolation.objects.create(
        plate_number=clean_plate,
        raw_ocr_plate=clean_raw,
        anonymous_rider=anonymous_rider,
        organization=organization,
        proof_image=proof_image,
        source=source
    )
    if anonymous_rider is not None:
        anonymous_rider.save(update_fields=['last_seen_at'])

    print(f"[ANONYMOUS DETECTED] Plate: {clean_plate} logged at {violation.detected_at} (Org: {organization.name if organization else 'Global'})")
    return violation
