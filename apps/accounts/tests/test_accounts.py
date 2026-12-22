import re
from io import BytesIO
from tempfile import TemporaryDirectory
from urllib.parse import urlparse

from PIL import Image
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import UserProfile

User = get_user_model()
PASSWORD = "A-strong-Passphrase-42"


class UserModelTests(TestCase):
    def test_create_user_normalises_email_and_hashes_password(self):
        user = User.objects.create_user(email="Jane@Example.COM", password=PASSWORD)
        self.assertEqual(user.email, "jane@example.com")
        self.assertNotEqual(user.password, PASSWORD)
        self.assertTrue(user.check_password(PASSWORD))
        self.assertFalse(user.is_staff)

    def test_email_is_required(self):
        with self.assertRaises(ValueError):
            User.objects.create_user(email="", password=PASSWORD)

    def test_create_superuser(self):
        admin = User.objects.create_superuser(email="admin@example.com", password=PASSWORD)
        self.assertTrue(admin.is_staff and admin.is_superuser)


class AuthenticationFlowTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="jane@example.com", password=PASSWORD)

    def test_workspace_requires_login(self):
        response = self.client.get(reverse("accounts:workspace"))
        self.assertRedirects(response, f"{reverse('accounts:login')}?next={reverse('accounts:workspace')}")

    def test_login_with_valid_credentials(self):
        response = self.client.post(
            reverse("accounts:login"), {"username": "JANE@example.com", "password": PASSWORD}
        )
        self.assertRedirects(response, reverse("accounts:workspace"))

    def test_login_with_wrong_password_is_rejected(self):
        response = self.client.post(
            reverse("accounts:login"), {"username": "jane@example.com", "password": "wrong"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.wsgi_request.user.is_authenticated)

    def test_logout_requires_post_and_ends_session(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("accounts:logout")).status_code, 405)
        self.assertRedirects(self.client.post(reverse("accounts:logout")), reverse("website:home"))
        self.assertEqual(self.client.get(reverse("accounts:workspace")).status_code, 302)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class RegistrationTests(TestCase):
    def data(self, **overrides):
        data = {
            "first_name": "Amina",
            "last_name": "Otieno",
            "email": "amina@example.com",
            "account_type": "personal",
            "password1": PASSWORD,
            "password2": PASSWORD,
        }
        data.update(overrides)
        return data

    def test_registration_signs_user_in_without_email_verification(self):
        response = self.client.post(reverse("accounts:register"), self.data())
        self.assertRedirects(response, reverse("accounts:workspace"))
        user = User.objects.get(email="amina@example.com")
        self.assertTrue(user.is_active)
        self.assertIsNone(user.email_verified_at)
        self.assertEqual(len(mail.outbox), 0)
        self.assertTrue(response.wsgi_request.user.is_authenticated)

    def test_invalid_verification_token_does_not_activate_account(self):
        user = User.objects.create_user(
            email="amina@example.com", password=PASSWORD, is_active=False
        )
        from django.utils.http import urlsafe_base64_encode
        from django.utils.encoding import force_bytes

        uidb64 = urlsafe_base64_encode(force_bytes(user.pk))
        response = self.client.post(
            reverse("accounts:verify_email", kwargs={"uidb64": uidb64, "token": "invalid-token"})
        )
        self.assertEqual(response.status_code, 400)
        user.refresh_from_db()
        self.assertFalse(user.is_active)

    def test_resend_verification_does_not_disclose_unknown_email(self):
        response = self.client.post(
            reverse("accounts:resend_verification"), {"email": "unknown@example.com"}
        )
        self.assertRedirects(response, reverse("accounts:verification_sent"))
        self.assertEqual(len(mail.outbox), 0)
        self.client.post(
            reverse("accounts:resend_verification"), {"email": "unknown@example.com"}
        )
        self.assertEqual(len(mail.outbox), 0)

    def test_duplicate_email_is_rejected_case_insensitively(self):
        User.objects.create_user(email="amina@example.com", password=PASSWORD)
        response = self.client.post(reverse("accounts:register"), self.data(email="AMINA@example.com"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(User.objects.count(), 1)

    def test_weak_password_is_rejected(self):
        response = self.client.post(
            reverse("accounts:register"), self.data(password1="12345678", password2="12345678")
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(User.objects.count(), 0)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class PasswordRecoveryTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="jane@example.com", password=PASSWORD)

    def test_password_reset_sends_link_and_updates_password(self):
        response = self.client.post(
            reverse("accounts:password_reset"), {"email": self.user.email}
        )
        self.assertRedirects(response, reverse("accounts:password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        reset_url = re.search(r"http://testserver\S+", mail.outbox[0].body).group(0)

        response = self.client.get(urlparse(reset_url).path)
        self.assertEqual(response.status_code, 302)
        confirm_path = response["Location"]
        self.assertEqual(self.client.get(confirm_path).status_code, 200)

        new_password = "Another-Strong-Passphrase-43"
        response = self.client.post(
            confirm_path,
            {"new_password1": new_password, "new_password2": new_password},
        )
        self.assertRedirects(response, reverse("accounts:password_reset_complete"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new_password))

    def test_password_reset_response_does_not_disclose_unknown_email(self):
        response = self.client.post(
            reverse("accounts:password_reset"), {"email": "unknown@example.com"}
        )
        self.assertRedirects(response, reverse("accounts:password_reset_done"))
        self.assertEqual(len(mail.outbox), 0)

    def test_password_change_requires_login_and_preserves_session(self):
        url = reverse("accounts:password_change")
        self.assertRedirects(
            self.client.get(url), f"{reverse('accounts:login')}?next={url}"
        )
        self.client.force_login(self.user)
        new_password = "Another-Strong-Passphrase-43"
        response = self.client.post(
            url,
            {
                "old_password": PASSWORD,
                "new_password1": new_password,
                "new_password2": new_password,
            },
        )
        self.assertRedirects(response, reverse("accounts:password_change_done"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new_password))
        self.assertEqual(self.client.get(reverse("accounts:workspace")).status_code, 200)


class UserProfileTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="amina@example.com",
            password=PASSWORD,
            first_name="Amina",
            last_name="Otieno",
        )
        self.client.force_login(self.user)
        self.url = reverse("accounts:profile")

        self.media_directory = TemporaryDirectory()
        self.addCleanup(self.media_directory.cleanup)
        self.media_settings = override_settings(MEDIA_ROOT=self.media_directory.name)
        self.media_settings.enable()
        self.addCleanup(self.media_settings.disable)

    @staticmethod
    def make_image(name="avatar.png", image_format="PNG", size=(24, 24)):
        buffer = BytesIO()
        Image.new("RGB", size, color=(36, 87, 167)).save(buffer, format=image_format)
        content_type = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}[image_format]
        return SimpleUploadedFile(name, buffer.getvalue(), content_type=content_type)

    def test_profile_requires_login(self):
        self.client.logout()
        self.assertRedirects(self.client.get(self.url), f"{reverse('accounts:login')}?next={self.url}")

    def test_profile_page_creates_and_displays_only_the_signed_in_users_profile(self):
        other = User.objects.create_user(email="other@example.com", password=PASSWORD)
        UserProfile.objects.create(user=other, bio="Private profile")

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Amina")
        self.assertContains(response, self.user.email)
        self.assertTrue(UserProfile.objects.filter(user=self.user).exists())
        self.assertEqual(UserProfile.objects.get(user=other).bio, "Private profile")

    def test_profile_update_changes_only_the_signed_in_users_details(self):
        other = User.objects.create_user(
            email="other@example.com", password=PASSWORD, first_name="Other"
        )
        UserProfile.objects.create(user=other, bio="Keep this bio")

        response = self.client.post(
            self.url,
            {
                "first_name": "  Amina  ",
                "last_name": "  Wanjiku ",
                "phone_number": "  +254700000000 ",
                "bio": "  Programme coordinator.  ",
                "user": other.pk,
            },
        )

        self.assertRedirects(response, self.url)
        self.user.refresh_from_db()
        self.assertEqual((self.user.first_name, self.user.last_name), ("Amina", "Wanjiku"))
        profile = UserProfile.objects.get(user=self.user)
        self.assertEqual(profile.phone_number, "+254700000000")
        self.assertEqual(profile.bio, "Programme coordinator.")
        other.refresh_from_db()
        self.assertEqual(other.first_name, "Other")
        self.assertEqual(UserProfile.objects.get(user=other).bio, "Keep this bio")

    def test_avatar_is_validated_stored_with_opaque_name_and_replaced_safely(self):
        response = self.client.post(
            self.url,
            {"first_name": "Amina", "last_name": "Otieno", "phone_number": "", "bio": "", "avatar": self.make_image()},
        )
        self.assertRedirects(response, self.url)
        profile = UserProfile.objects.get(user=self.user)
        first_name = profile.avatar.name
        self.assertTrue(first_name.startswith("profiles/"))
        self.assertNotEqual(first_name.rsplit("/", 1)[-1], "avatar.png")
        self.assertTrue(profile.avatar.storage.exists(first_name))
        page = self.client.get(self.url)
        self.assertContains(page, f'src="/media/{first_name}"')

        response = self.client.post(
            self.url,
            {"first_name": "Amina", "last_name": "Otieno", "phone_number": "", "bio": "", "avatar": self.make_image()},
        )
        self.assertRedirects(response, self.url)
        profile.refresh_from_db()
        self.assertNotEqual(profile.avatar.name, first_name)
        self.assertFalse(profile.avatar.storage.exists(first_name))
        self.assertTrue(profile.avatar.storage.exists(profile.avatar.name))

    def test_invalid_image_is_rejected(self):
        response = self.client.post(
            self.url,
            {
                "first_name": "Amina",
                "last_name": "Otieno",
                "phone_number": "",
                "bio": "",
                "avatar": SimpleUploadedFile("avatar.png", b"not an image", content_type="image/png"),
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("avatar", response.context["form"].errors)
        self.assertFalse(UserProfile.objects.get(user=self.user).avatar)

    def test_oversized_dimensions_are_rejected(self):
        response = self.client.post(
            self.url,
            {
                "first_name": "Amina",
                "last_name": "Otieno",
                "phone_number": "",
                "bio": "",
                "avatar": self.make_image(size=(4097, 1)),
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("avatar", response.context["form"].errors)
