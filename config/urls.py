from django.contrib import admin
from django.urls import path, include
from django.shortcuts import redirect
from django.conf import settings
from django.conf.urls.static import static

urlpatterns = [
    path('', lambda request: redirect('user_signup')),  # Redirects root '/' to signup
    path('admin/', admin.site.urls),
    path('api/', include('api.urls')),
    # All violation/officer/rider routes are defined in violations/urls.py
    path('', include('violations.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)