import uuid
from django.db import models
from django.conf import settings

class Offence(models.Model):
    STATUS_CHOICES = [
        ('PENDING_REVIEW', 'Pending Review'),  # Added for Dashboard
        ('WARNING_1', 'Warning 1'),
        ('WARNING_2', 'Warning 2'),
        ('UNPAID', 'Unpaid'),
        ('PAID', 'Paid'),
        ('DISMISSED', 'Dismissed'),            # Added for Dashboard
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.CASCADE, 
        related_name='user_offences'
    )
    vehicle = models.ForeignKey(
        'vehicles.Vehicle', 
        on_delete=models.CASCADE, 
        related_name='offences'
    )
    offence_number = models.IntegerField(default=1)
    # Default updated to PENDING_REVIEW
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING_REVIEW')
    fine_amount = models.DecimalField(max_digits=8, decimal_places=2, default=0.00)
    # Added null=True, blank=True so pending violations don't crash without a due date
    due_date = models.DateField(null=True, blank=True)
    proof_image = models.ImageField(upload_to='proofs/', null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    reminder_sent = models.BooleanField(default=False)
    
    # NEW: Tracks which officer reviewed this offence
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True, 
        related_name='reviewed_offences'
    )

    # Tracks which organization/admin this offence belongs to
    organization = models.ForeignKey(
        'Organization',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='offences'
    )

    def __str__(self):
        return f"Offence #{self.offence_number} - {self.vehicle.plate_number} ({self.status})"


class Organization(models.Model):
    name = models.CharField(max_length=150, unique=True)
    admin = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.CASCADE, 
        related_name='managed_organizations'
    )
    join_code = models.CharField(max_length=10, unique=True, editable=False)

    def save(self, *args, **kwargs):
        if not self.join_code:
            self.join_code = uuid.uuid4().hex[:8].upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} (Code: {self.join_code})"


class UserProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, 
        on_delete=models.CASCADE, 
        related_name='user_profile'
    )
    work_email = models.EmailField(unique=True)
    phone_number = models.CharField(max_length=15)
    organization = models.ForeignKey(
        Organization, 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True, 
        related_name='members'
    )

    def clean(self):
        super().clean()
        if self.pk:
            orig = UserProfile.objects.filter(pk=self.pk).values('organization_id').first()
            if orig and orig.get('organization_id') and self.organization_id and orig['organization_id'] != self.organization_id:
                from django.core.exceptions import ValidationError
                raise ValidationError("Riders are permanently bound to their organization and cannot switch.")

    def __str__(self):
        return f"{self.user.username} - {self.work_email}"


class AnonymousViolation(models.Model):
    # NEW: Status choices for review queue
    STATUS_CHOICES = [
        ('PENDING', 'Pending Review'),
        ('APPROVED', 'Approved'),
        ('DISMISSED', 'Dismissed'),
    ]

    plate_number = models.CharField(max_length=20, db_index=True)
    proof_image = models.ImageField(upload_to='anonymous_proofs/')
    detected_at = models.DateTimeField(auto_now_add=True)
    source = models.CharField(max_length=255, default='Live Stream')
    
    # NEW: Status and reviewer tracking
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True, 
        related_name='reviewed_anonymous'
    )

    # Tracks which organization/admin this anonymous violation was captured by
    organization = models.ForeignKey(
        Organization,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='anonymous_violations'
    )

    class Meta:
        ordering = ['-detected_at']

    def __str__(self):
        return f"Anonymous Plate: {self.plate_number} at {self.detected_at.strftime('%Y-%m-%d %H:%M:%S')}"