import re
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
    hidden_from_dashboard = models.BooleanField(default=False)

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


class AnonymousRider(models.Model):
    """
    Persistent profile for an officer-verified unregistered/visitor rider.
    Used for similarity-based repeat tracking and OCR alias memory.
    """
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='anonymous_riders'
    )
    display_name = models.CharField(max_length=100, blank=True)
    canonical_plate = models.CharField(max_length=20, db_index=True)
    ocr_aliases = models.TextField(blank=True, default='')
    notes = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-last_seen_at']
        constraints = [
            models.UniqueConstraint(
                fields=['organization', 'canonical_plate'],
                name='unique_anon_rider_plate_per_org'
            )
        ]

    @classmethod
    def generate_next_display_name(cls, organization):
        """Auto-generates sequential per-organization label like 'Visitor #001'."""
        qs = cls.objects.filter(organization=organization) if organization else cls.objects.filter(organization__isnull=True)
        max_num = 0
        for name in qs.values_list('display_name', flat=True):
            match = re.search(r'^Visitor\s*#(\d+)$', (name or '').strip(), re.IGNORECASE)
            if match:
                max_num = max(max_num, int(match.group(1)))
        return f"Visitor #{max_num + 1:03d}"

    def get_aliases(self):
        return [a.strip().upper() for a in (self.ocr_aliases or '').split(',') if a.strip()]

    def add_alias(self, raw_plate):
        clean = re.sub(r'[^A-Z0-9]', '', (raw_plate or '').upper())
        if not clean or clean == 'UNKNOWN' or clean == self.canonical_plate:
            return
        aliases = self.get_aliases()
        if clean not in aliases:
            aliases.append(clean)
            self.ocr_aliases = ','.join(aliases)

    @property
    def violation_count(self):
        return self.violations.exclude(status='DISMISSED').count()

    def save(self, *args, **kwargs):
        self.canonical_plate = re.sub(r'[^A-Z0-9]', '', (self.canonical_plate or '').upper())
        if not self.display_name or not self.display_name.strip():
            self.display_name = self.generate_next_display_name(self.organization)
        else:
            self.display_name = self.display_name.strip()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.display_name} ({self.canonical_plate})"


class AnonymousViolation(models.Model):
    # NEW: Status choices for review queue
    STATUS_CHOICES = [
        ('PENDING', 'Pending Review'),
        ('APPROVED', 'Approved'),
        ('DISMISSED', 'Dismissed'),
    ]

    plate_number = models.CharField(max_length=20, db_index=True)
    raw_ocr_plate = models.CharField(max_length=20, blank=True, default='')
    anonymous_rider = models.ForeignKey(
        AnonymousRider,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='violations'
    )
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
    hidden_from_dashboard = models.BooleanField(default=False)

    class Meta:
        ordering = ['-detected_at']

    def __str__(self):
        return f"Anonymous Plate: {self.plate_number} at {self.detected_at.strftime('%Y-%m-%d %H:%M:%S')}"