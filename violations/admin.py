from django.contrib import admin
from django.utils.html import format_html
from .models import Offence, Organization, UserProfile, AnonymousViolation, AnonymousRider


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ('name', 'admin', 'join_code')
    readonly_fields = ('join_code',)
    search_fields = ('name', 'join_code')


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'work_email', 'phone_number', 'organization')
    search_fields = ('user__username', 'work_email', 'phone_number')
    list_filter = ('organization',)


@admin.register(Offence)
class OffenceAdmin(admin.ModelAdmin):
    list_display = (
        'id', 
        'offence_number', 
        'user', 
        'vehicle', 
        'image_preview', 
        'status', 
        'fine_amount', 
        'due_date', 
        'reviewed_by', 
        'created_at'
    )
    list_filter = ('status', 'created_at', 'due_date')
    search_fields = ('vehicle__plate_number', 'user__username', 'offence_number')
    readonly_fields = ('created_at', 'image_preview_large')

    def image_preview(self, obj):
        if obj.proof_image:
            return format_html('<img src="{}" style="width: 80px; height: auto; border-radius: 4px;" />', obj.proof_image.url)
        return "No Image"
    image_preview.short_description = "Proof Snapshot"

    def image_preview_large(self, obj):
        if obj.proof_image:
            return format_html('<img src="{}" style="max-width: 400px; height: auto; border-radius: 8px;" />', obj.proof_image.url)
        return "No Image"
    image_preview_large.short_description = "Full Proof Image"


@admin.register(AnonymousRider)
class AnonymousRiderAdmin(admin.ModelAdmin):
    list_display = ('display_name', 'canonical_plate', 'organization', 'ocr_aliases', 'last_seen_at')
    search_fields = ('display_name', 'canonical_plate', 'ocr_aliases', 'notes')
    list_filter = ('organization', 'last_seen_at')


@admin.register(AnonymousViolation)
class AnonymousViolationAdmin(admin.ModelAdmin):
    list_display = (
        'id', 
        'plate_number', 
        'raw_ocr_plate',
        'anonymous_rider',
        'image_preview', 
        'status', 
        'reviewed_by', 
        'source', 
        'detected_at'
    )
    list_filter = ('status', 'detected_at', 'source')
    search_fields = ('plate_number',)
    readonly_fields = ('detected_at', 'image_preview_large')

    def image_preview(self, obj):
        if obj.proof_image:
            return format_html('<img src="{}" style="width: 80px; height: auto; border-radius: 4px;" />', obj.proof_image.url)
        return "No Image"
    image_preview.short_description = "Proof Snapshot"

    def image_preview_large(self, obj):
        if obj.proof_image:
            return format_html('<img src="{}" style="max-width: 400px; height: auto; border-radius: 8px;" />', obj.proof_image.url)
        return "No Image"
    image_preview_large.short_description = "Full Proof Image"