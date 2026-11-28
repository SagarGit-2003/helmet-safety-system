from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.db.models import Q

class EmailOrUsernameBackend(ModelBackend):
    """
    Custom authentication backend that allows users to log in using
    their username, primary email, or work email.
    """
    def authenticate(self, request, username=None, password=None, **kwargs):
        User = get_user_model()
        if username is None:
            username = kwargs.get(User.USERNAME_FIELD)

        if not username or not password:
            return None

        # Search by username, primary email, or work_email (case-insensitive)
        try:
            users = User.objects.filter(
                Q(username__iexact=username) |
                Q(email__iexact=username) |
                Q(work_email__iexact=username) |
                Q(user_profile__work_email__iexact=username)
            ).distinct()
        except Exception:
            return None

        for user in users:
            if user.check_password(password) and self.user_can_authenticate(user):
                return user

        return None
