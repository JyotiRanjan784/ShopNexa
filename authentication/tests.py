
import re
from django.core.cache import cache
from unittest.mock import patch
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from .models import EmailOTP


User = get_user_model()


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"
)
class AuthenticationTests(TestCase):

    def setUp(self):
        super().setUp()
        cache.clear()

    def create_unverified_user(self):
        user = User.objects.create_user(
            username="student@example.com",
            email="student@example.com",
            password="StrongPass123!",
            is_active=False,
        )

        otp = "123456"
        now = timezone.now()

        record = EmailOTP.objects.create(
            user=user,
            otp_hash=make_password(otp),
            created_at=now,
            expires_at=now + timedelta(minutes=5),
            last_resent_at=now,
        )

        session = self.client.session
        session["pending_verification_user_id"] = user.pk
        session.save()

        return user, record, otp

    def create_active_user(self):
        return User.objects.create_user(
            username="reset@example.com",
            email="reset@example.com",
            password="StrongPass123!",
            is_active=True,
        )

    def get_reset_link(self):
        match = re.search(
            r"http://testserver(/[^\s]+)",
            mail.outbox[0].body,
        )
        self.assertIsNotNone(match)
        return match.group(1)

    # --------------------------------------------------
    # LOGIN TESTS
    # --------------------------------------------------

    def test_login_rate_limit(self):
        url = reverse("authentication:login")

        for _ in range(5):
            response = self.client.post(
                url,
                {
                    "username": "unknown@example.com",
                    "password": "wrongpassword",
                },
            )
            self.assertNotEqual(response.status_code, 403)

        response = self.client.post(
            url,
            {
                "username": "unknown@example.com",
                "password": "wrongpassword",
            },
        )

        self.assertEqual(response.status_code, 403)

    def test_unverified_user_cannot_login(self):
        user = User.objects.create_user(
            username="inactive@example.com",
            email="inactive@example.com",
            password="StrongPass123!",
            is_active=False,
        )

        response = self.client.post(
            reverse("authentication:login"),
            {
                "username": user.email,
                "password": "StrongPass123!",
            },
        )

        self.assertFalse(
            response.wsgi_request.user.is_authenticated
        )
        self.assertNotIn(
            "_auth_user_id",
            self.client.session,
        )

    def test_verified_user_can_login(self):
        user = User.objects.create_user(
            username="active@example.com",
            email="active@example.com",
            password="StrongPass123!",
            is_active=True,
        )

        response = self.client.post(
            reverse("authentication:login"),
            {
                "username": user.email,
                "password": "StrongPass123!",
            },
        )

        self.assertRedirects(
            response,
            reverse("CustomerDashboard"),
        )

        self.assertIn(
            "_auth_user_id",
            self.client.session,
        )

    # --------------------------------------------------
    # REGISTRATION TESTS
    # --------------------------------------------------

    def test_registration_sends_otp_email(self):
        response = self.client.post(
            reverse("authentication:register"),
            {
                "first_name": "Test",
                "last_name": "Student",
                "email": "newstudent@example.com",
                "password1": "StrongPass123!",
                "password2": "StrongPass123!",
            },
        )

        self.assertRedirects(
            response,
            reverse("authentication:verify_otp"),
        )

        user = User.objects.get(email="newstudent@example.com")

        self.assertFalse(user.is_active)

        self.assertTrue(
            EmailOTP.objects.filter(user=user).exists()
        )

        self.assertEqual(len(mail.outbox), 1)

        self.assertEqual(
            mail.outbox[0].subject,
            "Verify your ShopNexa account",
        )

    @patch(
        "authentication.views.send_otp_email",
        side_effect=Exception("Email server unavailable"),
    )
    def test_registration_email_failure_does_not_leave_inactive_user(
        self, mock_send_email
    ):
        response = self.client.post(
            reverse("authentication:register"),
            {
                "first_name": "Test",
                "last_name": "Student",
                "email": "failed@example.com",
                "password1": "StrongPass123!",
                "password2": "StrongPass123!",
            },
        )

        self.assertRedirects(
            response,
            reverse("authentication:register"),
        )

        self.assertFalse(
            User.objects.filter(email="failed@example.com").exists()
        )

        self.assertFalse(
            EmailOTP.objects.filter(
                user__email="failed@example.com"
            ).exists()
        )

        self.assertNotIn(
            "pending_verification_user_id",
            self.client.session,
        )

        mock_send_email.assert_called_once()

    def test_registration_rate_limit(self):
        url = reverse("authentication:register")

        for _ in range(5):
            response = self.client.post(url, {})
            self.assertNotEqual(response.status_code, 403)

        response = self.client.post(url, {})

        self.assertEqual(response.status_code, 403)

    # --------------------------------------------------
    # OTP VERIFICATION TESTS
    # --------------------------------------------------

    def test_correct_otp_activates_account(self):
        user, record, otp = self.create_unverified_user()

        response = self.client.post(
            reverse("authentication:verify_otp"),
            {"otp": otp},
        )

        user.refresh_from_db()

        self.assertTrue(user.is_active)

        self.assertFalse(
            EmailOTP.objects.filter(user=user).exists()
        )

        self.assertEqual(response.status_code, 200)

    def test_incorrect_otp_does_not_activate_account(self):
        user, record, otp = self.create_unverified_user()

        self.client.post(
            reverse("authentication:verify_otp"),
            {"otp": "999999"},
        )

        user.refresh_from_db()
        record.refresh_from_db()

        self.assertFalse(user.is_active)
        self.assertEqual(record.attempts, 1)

    def test_expired_otp_is_rejected(self):
        user, record, otp = self.create_unverified_user()

        record.expires_at = timezone.now() - timedelta(minutes=1)
        record.save(update_fields=["expires_at"])

        session = self.client.session
        session["pending_verification_user_id"] = user.pk
        session.save()

        url = reverse("authentication:verify_otp")

        response = self.client.post(
            url,
            {"otp": otp},
        )

        self.assertEqual(response.status_code, 200)

        user.refresh_from_db()

        self.assertFalse(user.is_active)

        self.assertTrue(
            EmailOTP.objects.filter(user=user).exists()
        )

    def test_otp_cannot_be_reused_after_successful_verification(self):
        user, record, otp = self.create_unverified_user()

        session = self.client.session
        session["pending_verification_user_id"] = user.pk
        session.save()

        url = reverse("authentication:verify_otp")

        response = self.client.post(url, {"otp": otp})

        self.assertEqual(response.status_code, 200)

        user.refresh_from_db()

        self.assertTrue(user.is_active)

        self.assertFalse(
            EmailOTP.objects.filter(user=user).exists()
        )

        response = self.client.post(url, {"otp": otp})

        self.assertRedirects(
            response,
            reverse("authentication:register"),
        )

    def test_maximum_otp_attempts_block_verification(self):
        user, record, otp = self.create_unverified_user()

        session = self.client.session
        session["pending_verification_user_id"] = user.pk
        session.save()

        url = reverse("authentication:verify_otp")

        for _ in range(5):
            response = self.client.post(
                url,
                {"otp": "999999"},
            )
            self.assertEqual(response.status_code, 200)

        response = self.client.post(
            url,
            {"otp": otp},
        )

        self.assertEqual(response.status_code, 200)

        user.refresh_from_db()
        record.refresh_from_db()

        self.assertFalse(user.is_active)
        self.assertEqual(record.attempts, 5)

    def test_otp_attempt_limit_is_enforced(self):
        user, record, otp = self.create_unverified_user()

        record.attempts = 5
        record.save(update_fields=["attempts"])

        self.client.post(
            reverse("authentication:verify_otp"),
            {"otp": otp},
        )

        user.refresh_from_db()

        self.assertFalse(user.is_active)

    def test_verify_otp_rate_limit(self):
        user, record, otp = self.create_unverified_user()

        url = reverse("authentication:verify_otp")

        for _ in range(10):
            response = self.client.post(
                url,
                {"otp": "abc"},
            )
            self.assertNotEqual(response.status_code, 403)

        response = self.client.post(
            url,
            {"otp": "abc"},
        )

        self.assertEqual(response.status_code, 403)

    # --------------------------------------------------
    # OTP RESEND TESTS
    # --------------------------------------------------

    def test_resend_otp_obeys_cooldown(self):
        user, record, otp = self.create_unverified_user()

        response = self.client.post(
            reverse("authentication:resend_otp")
        )

        record.refresh_from_db()

        self.assertRedirects(
            response,
            reverse("authentication:verify_otp"),
        )

        self.assertEqual(record.resend_count, 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_resend_otp_succeeds_after_cooldown(self):
        user, record, otp = self.create_unverified_user()

        old_time = timezone.now() - timedelta(seconds=61)

        record.created_at = old_time
        record.last_resent_at = old_time

        record.save(
            update_fields=["created_at", "last_resent_at"]
        )

        response = self.client.post(
            reverse("authentication:resend_otp")
        )

        record.refresh_from_db()

        self.assertRedirects(
            response,
            reverse("authentication:verify_otp"),
        )

        self.assertEqual(record.resend_count, 1)
        self.assertEqual(len(mail.outbox), 1)

    @patch(
        "authentication.views.send_otp_email",
        side_effect=Exception("Email server unavailable"),
    )
    def test_resend_otp_email_failure_preserves_existing_otp(
        self, mock_send_email
    ):
        user, record, otp = self.create_unverified_user()

        original_hash = record.otp_hash
        original_expiry = record.expires_at

        old_time = timezone.now() - timedelta(seconds=61)

        record.created_at = old_time
        record.last_resent_at = old_time

        record.save(
            update_fields=["created_at", "last_resent_at"]
        )

        response = self.client.post(
            reverse("authentication:resend_otp")
        )

        record.refresh_from_db()

        self.assertRedirects(
            response,
            reverse("authentication:verify_otp"),
        )

        self.assertEqual(record.otp_hash, original_hash)
        self.assertEqual(record.expires_at, original_expiry)
        self.assertEqual(record.resend_count, 0)

        mock_send_email.assert_called_once()

    def test_maximum_otp_resends_is_enforced(self):
        user, record, otp = self.create_unverified_user()

        record.resend_count = 3

        old_time = timezone.now() - timedelta(seconds=61)
        record.created_at = old_time
        record.last_resent_at = old_time

        record.save(
            update_fields=[
                "resend_count",
                "created_at",
                "last_resent_at",
            ]
        )

        self.client.post(
            reverse("authentication:resend_otp")
        )

        record.refresh_from_db()

        self.assertEqual(record.resend_count, 3)
        self.assertEqual(len(mail.outbox), 0)

    def test_resend_otp_rate_limit(self):
        user, record, otp = self.create_unverified_user()

        old_time = timezone.now() - timedelta(seconds=61)

        record.created_at = old_time
        record.last_resent_at = old_time

        record.save(
            update_fields=["created_at", "last_resent_at"]
        )

        url = reverse("authentication:resend_otp")

        for _ in range(3):
            response = self.client.post(url)
            self.assertNotEqual(response.status_code, 403)

        response = self.client.post(url)

        self.assertEqual(response.status_code, 403)

    # --------------------------------------------------
    # PASSWORD RESET TESTS
    # --------------------------------------------------

    def test_password_reset_sends_email_to_active_user(self):
        self.create_active_user()

        response = self.client.post(
            reverse("authentication:forgot_password"),
            {"email": "reset@example.com"},
        )

        self.assertRedirects(
            response,
            reverse("authentication:forgot_password"),
        )

        self.assertEqual(len(mail.outbox), 1)

        self.assertEqual(
            mail.outbox[0].subject,
            "Reset Your ShopNexa Account Password",
        )

    def test_password_reset_does_not_reveal_unknown_email(self):
        response = self.client.post(
            reverse("authentication:forgot_password"),
            {"email": "unknown@example.com"},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)

        self.assertContains(
            response,
            "If an account exists with that email",
        )

    def test_inactive_user_does_not_receive_reset_email(self):
        User.objects.create_user(
            username="inactive@example.com",
            email="inactive@example.com",
            password="StrongPass123!",
            is_active=False,
        )

        self.client.post(
            reverse("authentication:forgot_password"),
            {"email": "inactive@example.com"},
        )

        self.assertEqual(len(mail.outbox), 0)

    def test_password_reset_changes_password_and_invalidates_old_link(self):
        user = self.create_active_user()

        self.client.post(
            reverse("authentication:forgot_password"),
            {"email": user.email},
        )

        reset_path = self.get_reset_link()

        response = self.client.get(
            reset_path,
            follow=True,
        )

        self.assertEqual(response.status_code, 200)

        confirm_path = response.request["PATH_INFO"]

        response = self.client.post(
            confirm_path,
            {
                "new_password1": "NewStrongPass456!",
                "new_password2": "NewStrongPass456!",
            },
        )

        self.assertRedirects(
            response,
            reverse("authentication:password_reset_complete"),
        )

        user.refresh_from_db()

        self.assertTrue(
            user.check_password("NewStrongPass456!")
        )

        self.assertFalse(
            user.check_password("StrongPass123!")
        )

        response = self.client.get(
            reset_path,
            follow=True,
        )

        self.assertContains(
            response,
            "Invalid or Expired Link",
        )

    def test_expired_password_reset_link_is_rejected(self):
        user = self.create_active_user()

        self.client.post(
            reverse("authentication:forgot_password"),
            {"email": user.email},
        )

        reset_path = self.get_reset_link()

        with override_settings(PASSWORD_RESET_TIMEOUT=-1):
            response = self.client.get(reset_path)

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            "Invalid or Expired Link",
        )

        user.refresh_from_db()

        self.assertTrue(
            user.check_password("StrongPass123!")
        )
