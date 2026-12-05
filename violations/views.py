import os
import re
from datetime import timedelta
from django.conf import settings
from django.utils import timezone
from django.db.models import Sum, Count, Q
from django.shortcuts import render, redirect, get_object_or_404
from django.http import StreamingHttpResponse
from django.contrib import messages
from django.contrib.auth import get_user_model, login, logout
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.admin.views.decorators import staff_member_required

# Import your existing forms and ML functions
from .forms import VideoUploadForm, UserSignUpForm, AdminSignUpForm, VehicleForm, JoinOrgForm, EmailLoginForm
from .cv_engine import run_video_detection, generate_live_stream
from .services import find_best_plate_match, get_anonymous_repetition_info

# Import your models
from .models import AnonymousViolation, AnonymousRider, Offence, UserProfile, Organization
from vehicles.models import Vehicle

User = get_user_model()


# =====================================================================
# AUTHENTICATION & ACCESS CONTROL
# =====================================================================

def is_officer(user):
    """
    Checks if a user is an Organization Admin, Traffic Officer, or Superuser.
    """
    return user.is_authenticated and (
        user.is_staff or 
        user.is_superuser or 
        Organization.objects.filter(admin=user).exists()
    )


def get_user_organization(user):
    """
    Returns the Organization managed by or affiliated with the given user.
    """
    if not user or not user.is_authenticated:
        return None
    org = Organization.objects.filter(admin=user).first()
    if org:
        return org
    profile = getattr(user, 'user_profile', None)
    if profile and profile.organization:
        return profile.organization
    return None


def user_signup(request):
    """
    Dual registration endpoint:
    - Tab 1: Rider Registration (Riders / Vehicle Owners)
    - Tab 2: Admin Registration (Organization Creators / Fleet Managers)
    """
    active_tab = request.GET.get('tab', 'rider')
    rider_form = UserSignUpForm()
    admin_form = AdminSignUpForm()

    if request.method == 'POST':
        signup_type = request.POST.get('signup_type', 'rider')
        active_tab = signup_type

        if signup_type == 'admin':
            admin_form = AdminSignUpForm(request.POST)
            if admin_form.is_valid():
                username = admin_form.cleaned_data['username']
                work_email = admin_form.cleaned_data['work_email']
                phone_number = admin_form.cleaned_data['phone_number']
                org_name = admin_form.cleaned_data['organization_name']
                password = admin_form.cleaned_data['password']

                admin_user = User.objects.create_user(
                    username=username,
                    email=work_email,
                    password=password,
                    work_email=work_email,
                    is_staff=True
                )
                org = Organization.objects.create(name=org_name, admin=admin_user)
                UserProfile.objects.create(
                    user=admin_user,
                    work_email=work_email,
                    phone_number=phone_number,
                    organization=org
                )
                login(request, admin_user, backend='accounts.backends.EmailOrUsernameBackend')
                messages.success(request, f"Organization '{org.name}' created! Share your Join Code '{org.join_code}' with riders.")
                return redirect('officer_dashboard')
        else:
            # Rider registration
            rider_form = UserSignUpForm(request.POST)
            if rider_form.is_valid():
                username = rider_form.cleaned_data['username']
                email = rider_form.cleaned_data['work_email']
                phone_number = rider_form.cleaned_data['phone_number']
                password = rider_form.cleaned_data['password']
                join_code = rider_form.cleaned_data.get('join_code')

                user = User.objects.create_user(
                    username=username,
                    email=email,
                    password=password,
                    work_email=email,
                    is_staff=False
                )
                org = None
                if join_code:
                    org = Organization.objects.filter(join_code=join_code).first()

                UserProfile.objects.create(
                    user=user,
                    work_email=email,
                    phone_number=phone_number,
                    organization=org
                )
                login(request, user, backend='accounts.backends.EmailOrUsernameBackend')
                return redirect('add_vehicle')

    return render(request, 'violations/signup.html', {
        'rider_form': rider_form,
        'admin_form': admin_form,
        'active_tab': active_tab,
        'form': rider_form  # Backward compatibility for existing unit tests
    })


def user_login(request):
    """
    Unified smart login for both Riders and Admins.
    Automatically redirects Admins -> Admin Dashboard and Riders -> Rider Portal.
    """
    if request.method == 'POST':
        form = EmailLoginForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            login(request, user)

            # Smart Role-Based Redirection
            if is_officer(user):
                return redirect('officer_dashboard')
            return redirect('user_dashboard')

    else:
        form = EmailLoginForm()
    return render(request, 'violations/login.html', {'form': form})


def user_logout(request):
    """
    Logs out the current session and redirects to login.
    """
    logout(request)
    return redirect('user_login')


@login_required
def add_vehicle(request):
    profile = getattr(request.user, 'user_profile', None)
    if request.method == 'POST':
        form = VehicleForm(request.POST)
        if form.is_valid():
            vehicle = form.save(commit=False)
            vehicle.user = request.user
            if profile and profile.organization:
                vehicle.organization = profile.organization
            vehicle.save()
            # If rider already belongs to an organization, take them to dashboard
            if profile and profile.organization:
                messages.success(request, f"Vehicle {vehicle.plate_number} registered successfully under {profile.organization.name}!")
                return redirect('user_dashboard')

            return redirect('join_organization')
    else:
        form = VehicleForm()
    return render(request, 'violations/add_vehicle.html', {'form': form})


@login_required
def join_organization(request):
    profile = getattr(request.user, 'user_profile', None)
    if profile is None:
        profile, _ = UserProfile.objects.get_or_create(
            user=request.user,
            defaults={
                'work_email': request.user.work_email or request.user.email or f"{request.user.username}@example.com",
                'phone_number': '0000000000'
            }
        )
    if profile.organization:
        messages.info(request, f"You are already permanently enrolled in organization '{profile.organization.name}'.")
        return redirect('user_dashboard')


    if request.method == 'POST':
        form = JoinOrgForm(request.POST)
        if form.is_valid():
            join_code = form.cleaned_data['join_code']
            org = Organization.objects.get(join_code=join_code)
            profile.organization = org
            profile.save()
            # Bind any unassigned vehicles of this rider to this organization
            Vehicle.objects.filter(user=request.user, organization__isnull=True).update(organization=org)
            messages.success(request, f"Successfully joined organization '{org.name}'!")
            return redirect('user_dashboard')

    else:
        form = JoinOrgForm()
    return render(request, 'violations/join_org.html', {'form': form})


@login_required
def user_dashboard(request):
    offences = Offence.objects.filter(user=request.user).order_by('-created_at')
    vehicles = Vehicle.objects.filter(user=request.user)
    
    total_offences = offences.count()
    unpaid_fines = offences.filter(status='UNPAID').aggregate(Sum('fine_amount'))['fine_amount__sum'] or 0.00

    profile = getattr(request.user, 'user_profile', None)
    organization_name = profile.organization.name if profile and profile.organization else "Not Joined"

    context = {
        'offences': offences,
        'vehicles': vehicles,
        'total_offences': total_offences,
        'total_fine': unpaid_fines,
        'organization_name': organization_name,
    }
    return render(request, 'violations/dashboard.html', context)


@staff_member_required
def upload_video_view(request):
    org = get_user_organization(request.user)
    active_source = request.GET.get('source', '')
    filename = request.GET.get('filename', '')

    if request.method == 'POST':
        form = VideoUploadForm(request.POST, request.FILES)
        if form.is_valid():
            video = request.FILES['video_file']
            temp_dir = os.path.join(settings.MEDIA_ROOT, 'temp_videos')
            os.makedirs(temp_dir, exist_ok=True)
            file_path = os.path.join(temp_dir, video.name)

            with open(file_path, 'wb+') as destination:
                for chunk in video.chunks():
                    destination.write(chunk)

            # Redirect to stream the uploaded video live with AI overlays on this page
            return redirect(f"/upload-video/?source={file_path}&filename={video.name}")
    else:
        form = VideoUploadForm()

    has_video = bool(active_source and os.path.exists(active_source))
    org_name = org.name if org else "Traffic Enforcement Authority"

    return render(request, 'violations/upload_video.html', {
        'form': form,
        'active_source': active_source,
        'filename': filename,
        'has_video': has_video,
        'org_name': org_name,
    })


@staff_member_required
def video_feed(request):
    """
    Streams live video frames from webcam or an uploaded video file path.
    """
    org = get_user_organization(request.user)
    source = request.GET.get('source', '0')
    return StreamingHttpResponse(
        generate_live_stream(video_source=source, organization=org),
        content_type='multipart/x-mixed-replace; boundary=frame'
    )


@staff_member_required
def live_monitor_portal(request):
    """
    Admin Control Center: Switch between Live Stream and Uploaded Video File inspection.
    """
    active_source = request.GET.get('source', '0')
    filename = request.GET.get('filename', '')

    if request.method == 'POST' and request.FILES.get('video_file'):
        video = request.FILES['video_file']
        temp_dir = os.path.join(settings.MEDIA_ROOT, 'temp_videos')
        os.makedirs(temp_dir, exist_ok=True)
        file_path = os.path.join(temp_dir, video.name)

        with open(file_path, 'wb+') as destination:
            for chunk in video.chunks():
                destination.write(chunk)

        # Redirect to monitor view with uploaded file source
        return redirect(f"/monitor/?source={file_path}&filename={video.name}")

    return render(request, 'violations/live_monitor.html', {
        'active_source': active_source,
        'filename': filename,
        'is_webcam': active_source == '0'
    })


@staff_member_required
def anonymous_violators_list(request):
    org = get_user_organization(request.user)
    if org:
        anonymous_list = AnonymousViolation.objects.filter(organization=org)
    elif request.user.is_superuser:
        anonymous_list = AnonymousViolation.objects.all()
    else:
        anonymous_list = AnonymousViolation.objects.none()
    return render(request, 'violations/anonymous_list.html', {'violations': anonymous_list})


# =====================================================================
# TRAFFIC OFFICER & ADMIN PORTAL
# =====================================================================

def _get_officer_violation_querysets(user, org):
    """Returns organization-scoped (offences_qs, anons_qs) for an officer/admin."""
    if org:
        offences_qs = Offence.objects.filter(Q(organization=org) | Q(user__user_profile__organization=org))
        anons_qs = AnonymousViolation.objects.filter(organization=org)
    elif user.is_superuser:
        offences_qs = Offence.objects.all()
        anons_qs = AnonymousViolation.objects.all()
    else:
        offences_qs = Offence.objects.none()
        anons_qs = AnonymousViolation.objects.none()
    return offences_qs, anons_qs


@login_required
def officer_dashboard(request):
    if not is_officer(request.user):
        messages.warning(request, "The Enforcement Dashboard is restricted to Organization Administrators and Officers.")
        return redirect('user_dashboard')

    org = get_user_organization(request.user)
    offences_qs, anons_qs = _get_officer_violation_querysets(request.user, org)

    today = timezone.now().date()
    start_of_month = today.replace(day=1)

    # 1. Total violations logged today
    offences_today = offences_qs.filter(created_at__date=today).count()
    anons_today = anons_qs.filter(detected_at__date=today).count()
    total_today = offences_today + anons_today

    # 2. Total pending reviews waiting for officer action
    pending_offences = offences_qs.filter(status='PENDING_REVIEW').count()
    pending_anons = anons_qs.filter(status='PENDING').count()
    pending_reviews = pending_offences + pending_anons

    # 3. Monthly Fines Sum
    fines_query = offences_qs.filter(
        created_at__date__gte=start_of_month
    ).exclude(status='DISMISSED').aggregate(total=Sum('fine_amount'))
    total_fines_month = fines_query['total'] or 0.00

    # 4. Database Match Rate (% of detected plates matched to registered users)
    matched_vehicles = offences_qs.count()
    unmatched_vehicles = anons_qs.count()
    total_detected = matched_vehicles + unmatched_vehicles
    match_rate = round((matched_vehicles / total_detected * 100), 1) if total_detected > 0 else 0.0

    # 5. Organization Details
    join_code = org.join_code if org else "NOT_ASSIGNED"
    org_name = org.name if org else "Surveillance Admin"

    # 6. Organization Registered Riders List & Tracked Anonymous Riders (Visitors)
    org_riders = []
    anonymous_riders = []
    if org:
        org_riders = UserProfile.objects.filter(organization=org).select_related('user').prefetch_related('user__vehicles', 'user__user_offences')
        anonymous_riders = AnonymousRider.objects.filter(organization=org).annotate(
            active_violation_count=Count('violations', filter=~Q(violations__status='DISMISSED'))
        ).order_by('-last_seen_at')
    elif request.user.is_superuser:
        anonymous_riders = AnonymousRider.objects.all().annotate(
            active_violation_count=Count('violations', filter=~Q(violations__status='DISMISSED'))
        ).order_by('-last_seen_at')

    # 7. Recent Violations for Admin Table (isolated to current admin's org, sorted newest-first across both types)
    recent_offences = list(
        offences_qs.filter(hidden_from_dashboard=False)
        .select_related('vehicle', 'user')
        .order_by('-created_at')[:30]
    )
    recent_anons = list(
        anons_qs.filter(hidden_from_dashboard=False)
        .select_related('anonymous_rider')
        .order_by('-detected_at')[:30]
    )

    for off in recent_offences:
        off.record_type = 'offence'
        off.sort_timestamp = off.created_at

    for anon in recent_anons:
        anon.record_type = 'anon'
        anon.sort_timestamp = anon.detected_at
        anon.rep_info = get_anonymous_repetition_info(anon, organization=org)

    recent_violations = recent_offences + recent_anons
    recent_violations.sort(key=lambda item: item.sort_timestamp, reverse=True)

    hidden_dashboard_count = (
        offences_qs.filter(hidden_from_dashboard=True).count()
        + anons_qs.filter(hidden_from_dashboard=True).count()
    )

    context = {
        'total_today': total_today,
        'pending_reviews': pending_reviews,
        'total_fines_month': total_fines_month,
        'match_rate': match_rate,
        'recent_offences': recent_offences,
        'recent_anons': recent_anons,
        'recent_violations': recent_violations,
        'hidden_dashboard_count': hidden_dashboard_count,
        'total_all': len(recent_violations),
        'total_offences_count': len(recent_offences),
        'total_anons_count': len(recent_anons),
        'join_code': join_code,
        'org_name': org_name,
        'org_riders': org_riders,
        'anonymous_riders': anonymous_riders,
    }
    return render(request, 'violations/officer_dashboard.html', context)


@login_required
@user_passes_test(is_officer)
def review_queue(view_request):
    org = get_user_organization(view_request.user)
    offences_qs, anons_qs = _get_officer_violation_querysets(view_request.user, org)

    pending_offences = offences_qs.filter(status='PENDING_REVIEW').select_related('vehicle', 'user').order_by('-created_at')
    pending_anons = list(anons_qs.filter(status='PENDING').select_related('anonymous_rider').order_by('-detected_at'))

    for anon in pending_anons:
        anon.rep_info = get_anonymous_repetition_info(anon, organization=org)

    show_mode = view_request.GET.get('show', 'pending')
    focus_type = view_request.GET.get('type', '')
    focus_id = view_request.GET.get('id', '')

    focused_anon = None
    focused_offence = None
    if focus_id.isdigit():
        if focus_type == 'anon':
            focused_anon = anons_qs.select_related('anonymous_rider', 'reviewed_by').filter(pk=int(focus_id)).first()
            if focused_anon:
                focused_anon.rep_info = get_anonymous_repetition_info(focused_anon, organization=org)
                if focused_anon.status == 'PENDING':
                    # Move to top of view as focused without duplicating
                    pending_anons = [a for a in pending_anons if a.id != focused_anon.id]
        elif focus_type == 'offence':
            focused_offence = offences_qs.select_related('vehicle', 'user', 'reviewed_by').filter(pk=int(focus_id)).first()
            if focused_offence and focused_offence.status == 'PENDING_REVIEW':
                pending_offences = pending_offences.exclude(pk=focused_offence.id)

    approved_offences = []
    approved_anons = []
    if show_mode == 'approved':
        approved_offences = list(
            offences_qs.filter(reviewed_by__isnull=False)
            .exclude(status__in=['PENDING_REVIEW', 'DISMISSED'])
            .select_related('vehicle', 'user', 'reviewed_by')
            .order_by('-created_at')[:30]
        )
        approved_anons = list(
            anons_qs.filter(status='APPROVED')
            .select_related('anonymous_rider', 'reviewed_by')
            .order_by('-detected_at')[:30]
        )
        for anon in approved_anons:
            anon.rep_info = get_anonymous_repetition_info(anon, organization=org)

    context = {
        'pending_offences': pending_offences,
        'pending_anons': pending_anons,
        'focused_anon': focused_anon,
        'focused_offence': focused_offence,
        'approved_offences': approved_offences,
        'approved_anons': approved_anons,
        'show_mode': show_mode,
    }
    return render(view_request, 'violations/review_queue.html', context)


@login_required
@user_passes_test(is_officer)
def approve_violation(view_request, v_type, pk):
    if view_request.method == 'POST':
        raw_corrected = view_request.POST.get('corrected_plate', '').strip().upper()
        corrected_plate = re.sub(r'[^A-Z0-9]', '', raw_corrected)
        visitor_name = view_request.POST.get('visitor_name', '').strip()
        visitor_notes = view_request.POST.get('visitor_notes', '').strip()

        if v_type == 'anon':
            anon_item = get_object_or_404(AnonymousViolation, pk=pk)
            fallback_plate = re.sub(r'[^A-Z0-9]', '', (anon_item.plate_number or '').upper())
            target_plate = corrected_plate if corrected_plate else (fallback_plate or 'UNKNOWN')

            assigned_org = anon_item.organization or get_user_organization(view_request.user)
            if not assigned_org and hasattr(view_request.user, 'user_profile') and view_request.user.user_profile.organization:
                assigned_org = view_request.user.user_profile.organization

            if assigned_org:
                vehicle_obj = Vehicle.objects.filter(plate_number__iexact=target_plate, organization=assigned_org).first()
            else:
                vehicle_obj = Vehicle.objects.filter(plate_number__iexact=target_plate).first()

            if vehicle_obj:
                user = vehicle_obj.user
                prev_offences = Offence.objects.filter(user=user).exclude(status='DISMISSED').count() + 1
                fine_amount = 0.0 if prev_offences <= 2 else (300.0 + (prev_offences - 3) * 150.0)
                status = 'WARNING_1' if prev_offences == 1 else ('WARNING_2' if prev_offences == 2 else 'UNPAID')
                due_date = timezone.now().date() + timedelta(days=10)

                Offence.objects.create(
                    user=user, vehicle=vehicle_obj, offence_number=prev_offences,
                    fine_amount=fine_amount, status=status, due_date=due_date,
                    proof_image=anon_item.proof_image, reviewed_by=view_request.user,
                    organization=assigned_org
                )
                anon_item.plate_number = target_plate
                anon_item.anonymous_rider = None
                anon_item.status = 'APPROVED'
                anon_item.reviewed_by = view_request.user
                anon_item.save()
                messages.success(view_request, f"Plate matched! Offence registered for User: {user.username} (Plate: {target_plate}).")
            else:
                original_ocr = anon_item.raw_ocr_plate or anon_item.plate_number
                if target_plate != 'UNKNOWN':
                    rider_qs = AnonymousRider.objects.filter(canonical_plate__iexact=target_plate)
                    if assigned_org:
                        rider_qs = rider_qs.filter(organization=assigned_org)
                    else:
                        rider_qs = rider_qs.filter(organization__isnull=True)
                    rider = rider_qs.first()

                    if rider is None:
                        rider = AnonymousRider(
                            organization=assigned_org,
                            canonical_plate=target_plate,
                            display_name=visitor_name,
                            notes=visitor_notes,
                        )
                    else:
                        if visitor_name:
                            rider.display_name = visitor_name
                        if visitor_notes:
                            rider.notes = visitor_notes

                    if original_ocr and original_ocr != 'UNKNOWN' and original_ocr != target_plate:
                        rider.add_alias(original_ocr)
                    rider.save()

                    anon_item.plate_number = target_plate
                    anon_item.raw_ocr_plate = original_ocr
                    anon_item.anonymous_rider = rider
                    anon_item.status = 'APPROVED'
                    anon_item.reviewed_by = view_request.user
                    anon_item.save()

                    # Retroactively link older unlinked anonymous detections with matching/similar plates
                    unlinked_qs = AnonymousViolation.objects.filter(
                        anonymous_rider__isnull=True
                    ).exclude(status='DISMISSED').exclude(pk=anon_item.pk)
                    if assigned_org:
                        unlinked_qs = unlinked_qs.filter(organization=assigned_org)
                    else:
                        unlinked_qs = unlinked_qs.filter(organization__isnull=True)

                    known_keys = [rider.canonical_plate] + rider.get_aliases()
                    alias_updated = False
                    for other in unlinked_qs:
                        if find_best_plate_match(other.plate_number, known_keys):
                            other_ocr = other.raw_ocr_plate or other.plate_number
                            other.raw_ocr_plate = other_ocr
                            other.plate_number = target_plate
                            other.anonymous_rider = rider
                            other.save(update_fields=['plate_number', 'raw_ocr_plate', 'anonymous_rider'])
                            if other_ocr and other_ocr != 'UNKNOWN' and other_ocr != target_plate:
                                rider.add_alias(other_ocr)
                                alias_updated = True
                    if alias_updated:
                        rider.save(update_fields=['ocr_aliases', 'last_seen_at'])

                    total_count = rider.violation_count
                    messages.info(
                        view_request,
                        f"Saved as {rider.display_name} ({rider.canonical_plate}) — {total_count} violation(s) on record."
                    )
                else:
                    anon_item.plate_number = target_plate
                    anon_item.status = 'APPROVED'
                    anon_item.reviewed_by = view_request.user
                    anon_item.save()
                    messages.info(view_request, "Approved as Anonymous Violation (Plate: UNKNOWN).")

        elif v_type == 'offence':
            offence_item = get_object_or_404(Offence, pk=pk)
            prev_offences = Offence.objects.filter(user=offence_item.user).exclude(pk=pk).exclude(status='DISMISSED').count() + 1
            offence_item.offence_number = prev_offences
            offence_item.status = 'WARNING_1' if prev_offences == 1 else ('WARNING_2' if prev_offences == 2 else 'UNPAID')
            offence_item.fine_amount = 0.0 if prev_offences <= 2 else (300.0 + (prev_offences - 3) * 150.0)
            offence_item.due_date = timezone.now().date() + timedelta(days=10)
            offence_item.reviewed_by = view_request.user
            offence_item.save()
            messages.success(view_request, f"Challan confirmed for Offence #{offence_item.id} (Fine: ₹{offence_item.fine_amount}).")

    return redirect('review_queue')


@login_required
@user_passes_test(is_officer)
def dismiss_violation(view_request, v_type, pk):
    if view_request.method == 'POST':
        if v_type == 'anon':
            anon_item = get_object_or_404(AnonymousViolation, pk=pk)
            anon_item.status = 'DISMISSED'
            anon_item.reviewed_by = view_request.user
            anon_item.save()
        elif v_type == 'offence':
            offence_item = get_object_or_404(Offence, pk=pk)
            offence_item.status = 'DISMISSED'
            offence_item.reviewed_by = view_request.user
            offence_item.save()

        messages.warning(view_request, "Incident dismissed as false positive.")

    return redirect('review_queue')




@login_required
@user_passes_test(is_officer)
def delete_user_view(request, user_id):
    """
    Permanently deletes a registered rider and their associated vehicles
    from the officer's organization database.
    """
    if request.method == 'POST':
        officer_org = get_user_organization(request.user)
        user_to_delete = get_object_or_404(User, id=user_id)

        # Security check: Officers cannot delete themselves
        if user_to_delete == request.user:
            messages.error(request, "You cannot delete your own officer account.")
            return redirect('officer_dashboard')

        # Security check: Cannot delete other admins or staff
        if user_to_delete.is_staff or user_to_delete.is_superuser:
            messages.error(request, "Administrative accounts cannot be deleted here.")
            return redirect('officer_dashboard')

        # Tenant isolation check: Ensure rider belongs to this officer's organization
        profile = getattr(user_to_delete, 'user_profile', None)
        if officer_org and profile and profile.organization != officer_org:
            messages.error(request, "Permission denied: This rider belongs to another organization.")
            return redirect('officer_dashboard')

        username = user_to_delete.username
        # Permanently delete user (cascades to UserProfile and Vehicle records)
        user_to_delete.delete()
        messages.success(request, f"Rider '{username}' and their registered vehicles have been permanently deleted.")

    return redirect('officer_dashboard')


@login_required
def delete_vehicle(request, vehicle_id):
    """
    Allows a logged-in rider to permanently remove one of their own registered vehicles.
    Includes strict ownership verification — a rider can only delete their own vehicles.
    """
    from vehicles.models import Vehicle as VehicleModel
    vehicle = get_object_or_404(VehicleModel, id=vehicle_id)

    # Security: Only the vehicle's owner can delete it
    if vehicle.user != request.user:
        messages.error(request, "You do not have permission to remove this vehicle.")
        return redirect('user_dashboard')


    if request.method == 'POST':
        plate = vehicle.plate_number
        vehicle.delete()
        messages.success(request, f"Vehicle {plate} has been successfully removed from your account.")

    return redirect('user_dashboard')


@login_required
@user_passes_test(is_officer)
def update_anonymous_rider(request, rider_id):
    """
    Allows an officer to rename a saved AnonymousRider, edit their canonical plate, or update notes.
    """
    if request.method == 'POST':
        officer_org = get_user_organization(request.user)
        rider = get_object_or_404(AnonymousRider, id=rider_id)

        if not request.user.is_superuser and officer_org and rider.organization != officer_org:
            messages.error(request, "Permission denied: This visitor record belongs to another organization.")
            return redirect('officer_dashboard')

        new_name = request.POST.get('display_name', '').strip()
        new_plate = re.sub(r'[^A-Z0-9]', '', request.POST.get('canonical_plate', '').strip().upper())
        new_notes = request.POST.get('notes', '').strip()

        if new_plate and new_plate != rider.canonical_plate:
            conflict_qs = AnonymousRider.objects.filter(
                organization=rider.organization,
                canonical_plate__iexact=new_plate
            ).exclude(id=rider.id)
            if conflict_qs.exists():
                messages.error(request, f"Another visitor already uses plate {new_plate}.")
                return redirect('officer_dashboard')
            rider.add_alias(rider.canonical_plate)
            rider.canonical_plate = new_plate
            rider.violations.update(plate_number=new_plate)

        if new_name:
            rider.display_name = new_name
        rider.notes = new_notes
        rider.save()
        messages.success(request, f"Updated visitor record: {rider.display_name} ({rider.canonical_plate}).")

    return redirect('officer_dashboard')


@login_required
@user_passes_test(is_officer)
def delete_anonymous_rider(request, rider_id):
    """
    Permanently removes a saved AnonymousRider from the organization's similarity watchlist
    while preserving past violation audit logs.
    """
    if request.method == 'POST':
        officer_org = get_user_organization(request.user)
        rider = get_object_or_404(AnonymousRider, id=rider_id)

        if not request.user.is_superuser and officer_org and rider.organization != officer_org:
            messages.error(request, "Permission denied: This visitor record belongs to another organization.")
            return redirect('officer_dashboard')

        label = f"{rider.display_name} ({rider.canonical_plate})"
        rider.delete()
        messages.success(request, f"Removed {label} from Tracked Anonymous Riders.")

    return redirect('officer_dashboard')


@login_required
@user_passes_test(is_officer)
def hide_dashboard_records(request):
    """
    Hides one or more selected violation records from the Officer Dashboard table
    WITHOUT deleting them from the database.
    """
    if request.method == 'POST':
        org = get_user_organization(request.user)
        offences_qs, anons_qs = _get_officer_violation_querysets(request.user, org)

        raw_items = request.POST.getlist('selected_records')
        single_item = request.POST.get('single_record')
        if single_item:
            raw_items.append(single_item)

        offence_ids = []
        anon_ids = []
        for entry in raw_items:
            if ':' not in entry:
                continue
            r_type, r_id = entry.split(':', 1)
            if not r_id.isdigit():
                continue
            if r_type == 'offence':
                offence_ids.append(int(r_id))
            elif r_type == 'anon':
                anon_ids.append(int(r_id))

        updated_count = 0
        if offence_ids:
            updated_count += offences_qs.filter(id__in=offence_ids).update(hidden_from_dashboard=True)
        if anon_ids:
            updated_count += anons_qs.filter(id__in=anon_ids).update(hidden_from_dashboard=True)

        if updated_count:
            messages.info(
                request,
                f"Removed {updated_count} record(s) from the dashboard view. All data remains preserved in the database."
            )
        else:
            messages.warning(request, "No matching records were selected.")

    return redirect('officer_dashboard')


@login_required
@user_passes_test(is_officer)
def restore_dashboard_records(request):
    """
    Restores previously hidden violation records back onto the Officer Dashboard table.
    """
    if request.method == 'POST':
        org = get_user_organization(request.user)
        offences_qs, anons_qs = _get_officer_violation_querysets(request.user, org)

        restored = (
            offences_qs.filter(hidden_from_dashboard=True).update(hidden_from_dashboard=False)
            + anons_qs.filter(hidden_from_dashboard=True).update(hidden_from_dashboard=False)
        )
        if restored:
            messages.success(request, f"Restored {restored} hidden record(s) back to the dashboard table.")

    return redirect('officer_dashboard')

