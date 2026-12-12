
from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone


class EmailOTP(models.Model):
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="email_otp"
    )

    otp_hash = models.CharField(
        max_length=128,
        blank=True,
        default=""
    )

    created_at = models.DateTimeField(
        default=timezone.now
    )

    expires_at = models.DateTimeField()

    last_resent_at = models.DateTimeField(
        null=True,
        blank=True
    )

    attempts = models.PositiveIntegerField(default=0)

    resend_count = models.PositiveSmallIntegerField(default=0)

    def is_expired(self):
        return timezone.now() >= self.expires_at

    def __str__(self):
        return f"Email verification for {self.user.email}"
