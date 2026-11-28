from django.urls import path
from .views import (
    ReportOffenceView,
    TriggerVideoProcessingAPIView,
    UserViolationsAPIView,
)

urlpatterns = [
    path('report-offence/', ReportOffenceView.as_view(), name='report-offence'),
    path('admin/process-video/', TriggerVideoProcessingAPIView.as_view(), name='admin-process-video'),
    path('user/offences/', UserViolationsAPIView.as_view(), name='user-offences'),
]