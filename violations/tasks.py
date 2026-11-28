from datetime import timedelta
from celery import shared_task
from django.utils import timezone
from django.core.mail import send_mail
from .models import Offence

@shared_task
def send_4day_reminder_emails():
    """
    Finds UNPAID offences created 4 or more days ago where no reminder has been sent yet.
    """
    four_days_ago = timezone.now() - timedelta(days=4)
    
    unpaid_offences = Offence.objects.filter(
        status='UNPAID',
        reminder_sent=False,
        created_at__lte=four_days_ago
    )

    sent_count = 0
    for offence in unpaid_offences:
        recipient = offence.user.work_email or offence.user.email
        if recipient:
            send_mail(
                subject=f"Urgent: Unpaid Helmet Violation Notice - {offence.vehicle.plate_number}",
                message=(
                    f"Dear {offence.user.username},\n\n"
                    f"This is an automated reminder that you have an unpaid helmet violation penalty of ₹{offence.fine_amount} "
                    f"for vehicle {offence.vehicle.plate_number}.\n\n"
                    f"Payment due date: {offence.due_date}.\n"
                    f"Please settle this balance to avoid additional penalties."
                ),
                from_email='notifications@helmetsafety.org',
                recipient_list=[recipient],
                fail_silently=False,
            )
            offence.reminder_sent = True
            offence.save()
            sent_count += 1

    return f"Sent {sent_count} reminder email(s)."