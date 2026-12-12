from django.urls import path
from . import views
from django.contrib.auth import views as django_auth_views
from django.urls import reverse_lazy

app_name = "authentication"

urlpatterns = [
    path("register/", views.register, name="register"),
    path("verify-otp/", views.verify_otp, name="verify_otp"),
    path("resend-otp/", views.resend_otp, name="resend_otp"),
    path("login/", views.user_login, name="login"),
    path("logout/", views.user_logout, name="logout"),
    path("forgot-password/", views.forgot_password, name="forgot_password"),
path(
    "reset/<uidb64>/<token>/",
    django_auth_views.PasswordResetConfirmView.as_view(
        template_name="authentication/password_reset_confirm.html",
        success_url=reverse_lazy("authentication:password_reset_complete"),
    ),
    name="password_reset_confirm",
),

path(
    "reset/complete/",
    django_auth_views.PasswordResetCompleteView.as_view(
        template_name="authentication/password_reset_complete.html"
    ),
    name="password_reset_complete",
),
]
