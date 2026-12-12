
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import (
    get_user_model,
    login,
    logout,
)
from django.contrib.auth.forms import (
    AuthenticationForm,
    PasswordResetForm,
)
from django.contrib.auth.hashers import (
    make_password,
    check_password,
)
from django.core.mail import send_mail
from django.shortcuts import render, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST
from django_ratelimit.decorators import ratelimit

from .forms import RegistrationForm
from .models import EmailOTP


User = get_user_model()

OTP_EXPIRY_MINUTES = 5
OTP_RESEND_COOLDOWN_SECONDS = 60
MAX_OTP_ATTEMPTS = 5
MAX_OTP_RESENDS = 3


def generate_otp():
    return str(secrets.randbelow(900000) + 100000)


def send_otp_email(user, otp):
    subject = "Verify your ShopNexa account"

    message = (
        f"Hello {user.first_name},\n\n"
        f"Your ShopNexa verification OTP is: {otp}\n\n"
        f"This OTP expires in {OTP_EXPIRY_MINUTES} minutes.\n"
        "Do not share this OTP with anyone.\n\n"
        "Thank you,\nShopNexa Team"
    )

    send_mail(
        subject,
        message,
        settings.DEFAULT_FROM_EMAIL,
        [user.email],
        fail_silently=False,
    )


@ratelimit(key="ip", rate="5/h", method="POST", block=True)
def register(request):
    if request.method == "POST":
        form = RegistrationForm(request.POST)

        if form.is_valid():
            user = form.save(commit=False)
            user.is_active = False
            user.save()

            now = timezone.now()
            otp = generate_otp()

            EmailOTP.objects.update_or_create(
                user=user,
                defaults={
                    "otp_hash": make_password(otp),
                    "created_at": now,
                    "expires_at": now + timedelta(
                        minutes=OTP_EXPIRY_MINUTES
                    ),
                    "last_resent_at": now,
                    "attempts": 0,
                    "resend_count": 0,
                },
            )

            request.session["pending_verification_user_id"] = user.pk

            try:
                send_otp_email(user, otp)

            except Exception:
                EmailOTP.objects.filter(user=user).delete()
                user.delete()

                request.session.pop(
                    "pending_verification_user_id",
                    None,
                )

                messages.error(
                    request,
                    "We could not send the verification email. "
                    "Please try registering again.",
                )

                return redirect("authentication:register")

            messages.success(
                request,
                "A verification OTP has been sent to your email.",
            )

            return redirect("authentication:verify_otp")

    else:
        form = RegistrationForm()

    return render(
        request,
        "authentication/register.html",
        {"form": form},
    )


@ratelimit(key="ip", rate="10/m", method="POST", block=True)
def verify_otp(request):
    user_id = request.session.get("pending_verification_user_id")

    if not user_id:
        messages.error(
            request,
            "Please register first to verify your email.",
        )
        return redirect("authentication:register")

    try:
        user = User.objects.get(
            pk=user_id,
            is_active=False,
        )
        otp_record = EmailOTP.objects.get(user=user)

    except (User.DoesNotExist, EmailOTP.DoesNotExist):
        request.session.pop(
            "pending_verification_user_id",
            None,
        )

        messages.error(
            request,
            "Verification session not found.",
        )

        return redirect("authentication:register")

    if request.method == "POST":
        entered_otp = request.POST.get("otp", "").strip()

        if not entered_otp.isdigit() or len(entered_otp) != 6:
            messages.error(
                request,
                "Enter a valid 6-digit OTP.",
            )

        elif otp_record.is_expired():
            messages.error(
                request,
                "OTP expired. Please request a new OTP.",
            )

        elif otp_record.attempts >= MAX_OTP_ATTEMPTS:
            messages.error(
                request,
                "Maximum verification attempts reached. "
                "Please request a new OTP.",
            )

        else:
            otp_record.attempts += 1
            otp_record.save(update_fields=["attempts"])

            if check_password(
                entered_otp,
                otp_record.otp_hash,
            ):
                user.is_active = True
                user.save(update_fields=["is_active"])

                otp_record.delete()

                request.session.pop(
                    "pending_verification_user_id",
                    None,
                )

                messages.success(
                    request,
                    "Your email has been verified. "
                    "Your account is now active. Please log in.",
                )

                return render(
                    request,
                    "authentication/verified.html",
                )

            messages.error(
                request,
                "Incorrect OTP. Please try again.",
            )

    return render(
        request,
        "authentication/verify_otp.html",
        {"email": user.email},
    )


@require_POST
@ratelimit(key="ip", rate="3/h", method="POST", block=True)
def resend_otp(request):
    user_id = request.session.get("pending_verification_user_id")

    if not user_id:
        messages.error(request, "Please register first.")
        return redirect("authentication:register")

    try:
        user = User.objects.get(
            pk=user_id,
            is_active=False,
        )
        otp_record = EmailOTP.objects.get(user=user)

    except (User.DoesNotExist, EmailOTP.DoesNotExist):
        messages.error(
            request,
            "Verification session not found.",
        )
        return redirect("authentication:register")

    now = timezone.now()

    # Check maximum resend limit.
    if otp_record.resend_count >= MAX_OTP_RESENDS:
        messages.error(
            request,
            "Maximum OTP resend limit reached.",
        )
        return redirect("authentication:verify_otp")

    # Check resend cooldown.
    cooldown_reference = (
        otp_record.last_resent_at or otp_record.created_at
    )

    elapsed = (
        now - cooldown_reference
    ).total_seconds()

    if elapsed < OTP_RESEND_COOLDOWN_SECONDS:
        remaining = int(
            OTP_RESEND_COOLDOWN_SECONDS - elapsed
        )

        messages.error(
            request,
            f"Please wait {remaining} seconds before "
            "requesting another OTP.",
        )

        return redirect("authentication:verify_otp")

    # Generate and send a new OTP.
    otp = generate_otp()

    try:
        send_otp_email(user, otp)

    except Exception:
        messages.error(
            request,
            "Could not send the OTP. Please try again later.",
        )
        return redirect("authentication:verify_otp")

    # Update OTP record only after successful email sending.
    otp_record.otp_hash = make_password(otp)
    otp_record.created_at = now
    otp_record.expires_at = now + timedelta(
        minutes=OTP_EXPIRY_MINUTES
    )
    otp_record.last_resent_at = now
    otp_record.attempts = 0
    otp_record.resend_count += 1

    otp_record.save()

    messages.success(
        request,
        "A new OTP has been sent to your email.",
    )

    return redirect("authentication:verify_otp")


@ratelimit(key="ip", rate="5/m", method="POST", block=True)
def user_login(request):
    if request.method == "POST":
        form = AuthenticationForm(
            request,
            data=request.POST,
        )

        if form.is_valid():
            user = form.get_user()
            login(request, user)

            messages.success(
                request,
                "Login successful!",
            )

            return redirect("CustomerDashboard")

        messages.error(
            request,
            "Invalid email or password.",
        )

    else:
        form = AuthenticationForm()

    return render(
        request,
        "authentication/login.html",
        {"form": form},
    )


def user_logout(request):
    logout(request)

    messages.success(
        request,
        "You have been logged out.",
    )

    return redirect("authentication:login")


def forgot_password(request):
    if request.method == "POST":
        form = PasswordResetForm(request.POST)

        if form.is_valid():
            form.save(
                request=request,
                use_https=request.is_secure(),
                email_template_name="authentication/password_reset_email.html",
                subject_template_name="authentication/password_reset_subject.txt",
            )

            messages.success(
                request,
                "If an account exists with that email, "
                "a password reset link has been sent.",
            )

            return redirect("authentication:forgot_password")

    else:
        form = PasswordResetForm()

    return render(
        request,
        "authentication/forgot_password.html",
        {"form": form},
    )
