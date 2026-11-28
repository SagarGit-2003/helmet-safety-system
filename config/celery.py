import os
from celery import Celery

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

app = Celery('config')
# Uses 'CELERY_' prefix for all settings in settings.py
app.config_from_object('django.conf:settings', namespace='CELERY')
# Automatically discovers tasks.py files across installed apps
app.autodiscover_tasks()