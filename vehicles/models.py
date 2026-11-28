# pyrefly: ignore[missing-import]
from django.db import models
# pyrefly: ignore[missing-import]
from django.conf import settings

class Vehicle(models.Model):
    # Links vehicle to user. If user is deleted, CASCADE deletes their vehicle records.
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='vehicles'
    )
    # Organization that owns this vehicle record (strict tenant isolation)
    organization = models.ForeignKey(
        'violations.Organization',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='vehicles',
        db_index=True
    )
    # Unique plate string with db_index for high-speed OCR query matching
    plate_number = models.CharField(max_length=20, unique=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if not self.organization_id and self.user_id:
            profile = getattr(self.user, 'user_profile', None)
            if profile and profile.organization_id:
                self.organization = profile.organization
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.plate_number} ({self.user.username})"