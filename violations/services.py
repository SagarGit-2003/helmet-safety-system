from datetime import timedelta
from django.utils import timezone
from .models import AnonymousViolation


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


def log_anonymous_violation(plate_number, proof_image, source="Live Stream", cooldown_seconds=60, organization=None):
    """
    Logs an unregistered plate violation.
    Includes a cooldown per plate to avoid duplicate database spam.
    Links the anonymous violation to the organization whose stream/video captured it.
    """
    clean_plate = plate_number.upper().strip() if plate_number else "UNKNOWN"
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
        organization=organization,
        proof_image=proof_image,
        source=source
    )
    print(f"[ANONYMOUS DETECTED] Plate: {clean_plate} logged at {violation.detected_at} (Org: {organization.name if organization else 'Global'})")
    return violation