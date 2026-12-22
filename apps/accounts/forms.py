from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.core.exceptions import ValidationError
from django.db import transaction
from pathlib import Path

from .models import User, UserProfile


class BootstrapFormMixin:
    """Applies Bootstrap 5 classes so templates stay free of styling logic."""

    def _style_fields(self):
        for field in self.fields.values():
            css = (
                "form-check-input"
                if isinstance(field.widget, (forms.CheckboxInput, forms.RadioSelect))
                else "form-control"
            )
            field.widget.attrs["class"] = f"{field.widget.attrs.get('class', '')} {css}".strip()


class LoginForm(BootstrapFormMixin, AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = "Email address"
        self.fields["username"].widget.attrs["autocomplete"] = "email"
        self._style_fields()

    def clean_username(self):
        return self.cleaned_data["username"].strip().lower()


class RegistrationForm(BootstrapFormMixin, UserCreationForm):
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    account_type = forms.ChoiceField(
        label="Workspace type",
        choices=User.AccountType.choices,
        widget=forms.RadioSelect,
        initial=User.AccountType.PERSONAL,
    )

    class Meta:
        model = User
        fields = ["first_name", "last_name", "email", "account_type"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].widget.attrs["autocomplete"] = "email"
        self._style_fields()

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email address already exists.")
        return email


class ResendVerificationForm(BootstrapFormMixin, forms.Form):
    email = forms.EmailField(label="Email address")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].widget.attrs["autocomplete"] = "email"
        self._style_fields()


class UserProfileForm(BootstrapFormMixin, forms.ModelForm):
    MAX_AVATAR_BYTES = 5 * 1024 * 1024
    MAX_AVATAR_DIMENSION = 4096
    ALLOWED_FORMATS = {
        "JPEG": {".jpg", ".jpeg"},
        "PNG": {".png"},
        "WEBP": {".webp"},
    }

    first_name = forms.CharField(max_length=150, required=False)
    last_name = forms.CharField(max_length=150, required=False)

    class Meta:
        model = UserProfile
        fields = ["first_name", "last_name", "phone_number", "bio", "avatar"]
        widgets = {
            "phone_number": forms.TextInput(attrs={"autocomplete": "tel"}),
            "bio": forms.Textarea(attrs={"rows": 4, "maxlength": 500}),
            "avatar": forms.ClearableFileInput(
                attrs={"accept": "image/jpeg,image/png,image/webp"}
            ),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user or (self.instance.user if self.instance and self.instance.pk else None)
        if self.user:
            self.fields["first_name"].initial = self.user.first_name
            self.fields["last_name"].initial = self.user.last_name
        self.fields["avatar"].help_text = "JPEG, PNG or WebP, up to 5 MB and 4096 × 4096 pixels."
        self._style_fields()

    def clean_phone_number(self):
        return self.cleaned_data["phone_number"].strip()

    def clean_bio(self):
        return self.cleaned_data["bio"].strip()

    def clean_avatar(self):
        avatar = self.cleaned_data.get("avatar")
        if not avatar:
            return avatar
        if avatar.size > self.MAX_AVATAR_BYTES:
            raise ValidationError("The avatar must be 5 MB or smaller.")

        image = getattr(avatar, "image", None)
        image_format = getattr(image, "format", "")
        allowed_extensions = self.ALLOWED_FORMATS.get(image_format)
        if not allowed_extensions or Path(avatar.name).suffix.lower() not in allowed_extensions:
            raise ValidationError("Upload a matching JPEG, PNG or WebP image.")
        if max(image.size) > self.MAX_AVATAR_DIMENSION:
            raise ValidationError("The avatar dimensions must be 4096 × 4096 pixels or smaller.")
        return avatar

    def save(self, commit=True):
        profile = super().save(commit=False)
        if self.user is None:
            raise ValueError("A user is required to save a profile.")
        profile.user = self.user
        self.user.first_name = self.cleaned_data["first_name"].strip()
        self.user.last_name = self.cleaned_data["last_name"].strip()

        if commit:
            with transaction.atomic():
                self.user.save(update_fields=["first_name", "last_name", "updated_at"])
                profile.save()
                self.save_m2m()
        return profile
