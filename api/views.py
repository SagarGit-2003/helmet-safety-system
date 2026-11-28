from datetime import timedelta
from django.utils import timezone
from rest_framework.views import APIView
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.response import Response
from rest_framework import status, permissions

from vehicles.models import Vehicle
from violations.models import Offence, AnonymousViolation, Organization, UserProfile
from .serializers import OffenceReportSerializer
from cv_engine.stream_processor import process_video_stream


class ReportOffenceView(APIView):
    parser_classes = [MultiPartParser, FormParser]
    serializer_class = OffenceReportSerializer  # Tells DRF how to render the HTML form

    def post(self, request, *args, **kwargs):
        serializer = OffenceReportSerializer(data=request.data)
        
        # Validate incoming fields
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        clean_plate = serializer.validated_data['plate_number'].strip().upper()
        proof_image = serializer.validated_data['proof_image']

        # Match Vehicle in Database
        try:
            vehicle = Vehicle.objects.get(plate_number=clean_plate)
        except Vehicle.DoesNotExist:
            return Response(
                {"error": f"Vehicle '{clean_plate}' not registered in system."},
                status=status.HTTP_404_NOT_FOUND
            )

        user = vehicle.user

        # Calculate Penalty Escalation
        previous_offences_count = Offence.objects.filter(user=user).count()
        current_offence_number = previous_offences_count + 1

        if current_offence_number == 1:
            fine_amount = 0.00
            offence_status = 'WARNING_1'
        elif current_offence_number == 2:
            fine_amount = 0.00
            offence_status = 'WARNING_2'
        elif current_offence_number == 3:
            fine_amount = 300.00
            offence_status = 'UNPAID'
        else:
            fine_amount = 300.00 + ((current_offence_number - 3) * 150.00)
            offence_status = 'UNPAID'

        due_date = timezone.now().date() + timedelta(days=10)

        offence = Offence.objects.create(
            user=user,
            vehicle=vehicle,
            offence_number=current_offence_number,
            fine_amount=fine_amount,
            status=offence_status,
            due_date=due_date,
            proof_image=proof_image
        )

        return Response({
            "status": "success",
            "offence_id": offence.id,
            "user": user.username,
            "plate_number": vehicle.plate_number,
            "offence_number": current_offence_number,
            "fine_amount": fine_amount,
            "offence_status": offence_status,
            "due_date": str(due_date)
        }, status=status.HTTP_201_CREATED)


class TriggerVideoProcessingAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        # Locate Organization managed by this admin user
        org = Organization.objects.filter(admin=request.user).first()
        if not org and hasattr(request.user, 'user_profile'):
            org = request.user.user_profile.organization

        if not org:
            return Response({"error": "No Organization linked to this user account."}, status=status.HTTP_400_BAD_REQUEST)

        video_path = request.data.get("video_path")
        if not video_path:
            return Response({"error": "video_path parameter is required."}, status=status.HTTP_400_BAD_REQUEST)

        success = process_video_stream(video_path, organization=org)

        if success:
            return Response({"status": "success", "message": "Video processed successfully."})
        return Response({"status": "error", "message": "Failed to process video source."}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class UserViolationsAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        # Query offences linked to logged-in user
        user_offences = Offence.objects.filter(user=request.user)

        # Sum up total unpaid dues
        pending_dues = sum(o.fine_amount for o in user_offences if o.status == 'UNPAID')

        data = []
        for o in user_offences:
            data.append({
                "id": o.id,
                "offence_number": o.offence_number,
                "plate_number": o.vehicle.plate_number if o.vehicle else "N/A",
                "fine_amount": float(o.fine_amount),
                "status": o.status,
                "due_date": str(o.due_date),
                "created_at": o.created_at.strftime("%Y-%m-%d %H:%M:%S"),
                "proof_image": request.build_absolute_uri(o.proof_image.url) if o.proof_image else None
            })

        return Response({
            "total_pending_dues": pending_dues,
            "offences_count": len(user_offences),
            "offences": data
        })