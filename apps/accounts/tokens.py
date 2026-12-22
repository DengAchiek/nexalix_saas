"""Purpose-specific tokens for account email verification."""
from django.contrib.auth.tokens import PasswordResetTokenGenerator


class EmailVerificationTokenGenerator(PasswordResetTokenGenerator):
    key_salt = "apps.accounts.tokens.EmailVerificationTokenGenerator"

    def _make_hash_value(self, user, timestamp):
        return (
            f"{user.pk}{user.password}{timestamp}{user.email}"
            f"{user.is_active}{user.email_verified_at}"
        )


email_verification_token = EmailVerificationTokenGenerator()
