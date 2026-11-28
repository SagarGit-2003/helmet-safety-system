from rest_framework import serializers

class OffenceReportSerializer(serializers.Serializer):
    plate_number = serializers.CharField(max_length=20)
    proof_image = serializers.ImageField()