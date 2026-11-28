import os
import django

# Initialize Django Environment
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from violations.models import Offence, AnonymousViolation
from cv_engine.stream_processor import process_video_stream

class DummyOrg:
    id = 1
    name = "Traffic Surveillance Test"

def run_test():
    video_path = r"C:\Users\sangi\Desktop\Stock videos\Moving Scooty WH.mp4"

    if not os.path.exists(video_path):
        print(f"[ERROR] Video file not found: {video_path}")
        return

    print(f"[PROCESSING] Pipeline starting on video: {video_path}\n")

    # Record existing ID sets before processing to accurately catch new entries
    offence_ids_before = set(Offence.objects.values_list('id', flat=True))
    anon_ids_before = set(AnonymousViolation.objects.values_list('id', flat=True))

    # Run stream processor
    process_video_stream(
        video_source_path=video_path,
        organization=DummyOrg(),
        frame_skip=2,
        incident_cooldown_sec=5.0
    )

    # Fetch new records created during this run
    new_offences = list(Offence.objects.exclude(id__in=offence_ids_before).select_related('vehicle', 'user'))
    new_anons = list(AnonymousViolation.objects.exclude(id__in=anon_ids_before))

    print("\n" + "=" * 60)
    print("                 PIPELINE RUN RESULTS")
    print("=" * 60)

    if not new_offences and not new_anons:
        print("RESULT: No violations logged in this run.")
    else:
        # Display registered offences
        for off in new_offences:
            plate = off.vehicle.plate_number if off.vehicle else "UNKNOWN"
            user_name = off.user.username if off.user else "UNKNOWN"
            img_path = off.proof_image.path if off.proof_image else "N/A"
            print(f"[REGISTERED OFFENCE] User: {user_name} | Plate: {plate}")
            print(f" └─ Proof: {img_path}\n")

        # Display anonymous violations
        for anon in new_anons:
            img_path = anon.proof_image.path if anon.proof_image else "N/A"
            print(f"[ANONYMOUS VIOLATION] Plate: {anon.plate_number}")
            print(f" └─ Proof: {img_path}\n")

    print("=" * 60 + "\n")

if __name__ == "__main__":
    run_test()