from django import forms
from django.db import models
from django.contrib.auth import get_user_model, authenticate
from django.contrib.auth.forms import AuthenticationForm
from .models import UserProfile, Organization
from vehicles.models import Vehicle

import re

User = get_user_model()


class UserSignUpForm(forms.Form):
    """
    Registration form for Riders / Vehicle Owners.
    """
    username = forms.CharField(
        max_length=150, 
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Choose a Username'})
    )
    work_email = forms.EmailField(
        label="Email Address",
        widget=forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'Email (Personal or Work)'})
    )
    phone_number = forms.CharField(
        max_length=15, 
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Mobile Number'})
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Choose a Password'})
    )
    join_code = forms.CharField(
        max_length=10, 
        required=True,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Org Invite Code (Required)'}),
        error_messages={'required': 'A valid Organization Invite Code is required to register.'}
    )

    def clean_username(self):
        username = self.cleaned_data.get('username', '').strip()
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("This username is already taken. Please choose another.")
        return username

    def clean_work_email(self):
        email = self.cleaned_data.get('work_email', '').strip().lower()
        if UserProfile.objects.filter(work_email__iexact=email).exists() or User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("This email is already registered.")
        return email

    def clean_join_code(self):
        code = self.cleaned_data.get('join_code', '').strip().upper()
        if not code:
            raise forms.ValidationError("A valid Organization Invite Code is required to register.")
        if not Organization.objects.filter(join_code=code).exists():
            raise forms.ValidationError("No organization found with this Join Code. Please verify with your admin.")
        return code


class AdminSignUpForm(forms.Form):
    """
    Registration form for Organization Admins / Fleet Managers / Traffic Officers.
    Automatically provisions a new Organization with a unique join code.
    """
    username = forms.CharField(
        max_length=150, 
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Admin Username'})
    )
    work_email = forms.EmailField(
        label="Work Email",
        widget=forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'admin@company.com'})
    )
    phone_number = forms.CharField(
        max_length=15, 
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Contact Phone Number'})
    )
    organization_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. City Surveillance or Courier Fleet'})
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Admin Password'})
    )

    def clean_username(self):
        username = self.cleaned_data.get('username', '').strip()
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("This username is already taken. Please choose another.")
        return username

    def clean_work_email(self):
        email = self.cleaned_data.get('work_email', '').strip().lower()
        if UserProfile.objects.filter(work_email__iexact=email).exists() or User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("This work email is already registered.")
        return email

    def clean_organization_name(self):
        name = self.cleaned_data.get('organization_name', '').strip()
        if Organization.objects.filter(name__iexact=name).exists():
            raise forms.ValidationError("An organization with this name already exists. Please choose a different name.")
        return name


class VehicleForm(forms.ModelForm):
    class Meta:
        model = Vehicle
        fields = ['plate_number']
        widgets = {
            'plate_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. GJ06JP2989'}),
        }

    def clean_plate_number(self):
        plate = self.cleaned_data.get('plate_number', '')
        normalized_plate = re.sub(r'[^A-Z0-9]', '', plate.upper())
        if len(normalized_plate) < 6:
            raise forms.ValidationError("Please enter a valid vehicle license plate number.")
        if Vehicle.objects.filter(plate_number=normalized_plate).exists():
            raise forms.ValidationError("This vehicle license plate is already registered.")
        return normalized_plate


class JoinOrgForm(forms.Form):
    join_code = forms.CharField(
        max_length=10, 
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. A1B2C3D4'})
    )

    def clean_join_code(self):
        code = self.cleaned_data.get('join_code', '').upper().strip()
        if not Organization.objects.filter(join_code=code).exists():
            raise forms.ValidationError("No organization available with this code. Please check with your administrator.")
        return code


class EmailLoginForm(AuthenticationForm):
    username = forms.CharField(
        label="Username or Email", 
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Enter your username or email'})
    )
    password = forms.CharField(
        label="Password", 
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Enter your password'})
    )

    def clean(self):
        username = self.cleaned_data.get('username')
        password = self.cleaned_data.get('password')

        if username and password:
            self.user_cache = authenticate(self.request, username=username, password=password)
            if self.user_cache is None:
                # Check if account exists at all or was deleted
                user_exists = User.objects.filter(
                    models.Q(username__iexact=username) |
                    models.Q(email__iexact=username) |
                    models.Q(work_email__iexact=username)
                ).exists()

                if not user_exists:
                    raise forms.ValidationError(
                        "No account found with this username or email. Your account may have been removed by an administrator.",
                        code='account_not_found'
                    )
                else:
                    raise forms.ValidationError(
                        "Incorrect password. Please verify and try again.",
                        code='invalid_password'
                    )
            else:
                self.confirm_login_allowed(self.user_cache)

        return self.cleaned_data


class VideoUploadForm(forms.Form):
    video_file = forms.FileField(
        widget=forms.FileInput(attrs={'class': 'form-control', 'accept': 'video/*'})
    )