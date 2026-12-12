
from django.urls import path
from . import views
from authentication import views as auth_views


urlpatterns = [
    path("", views.index, name="index"),
    path("about/", views.about, name="AboutUs"),
    path("contact/", views.contact, name="ContactUs"),
    path("tracker/", views.tracker, name="TrackingStatus"),
    path("search/", views.search, name="Search"),

    path(
        "products/<int:myid>/",
        views.productView,
        name="productView"
    ),

    path("checkout/", views.checkout, name="Checkout"),

    # Razorpay payment URLs
    path("payment/", views.payment, name="payment"),
    path(
        "payment-success/",
        views.payment_success,
        name="payment_success"
    ),
    path(
        "payment-failed/",
        views.payment_failed,
        name="payment_failed"
    ),
    path(
        "razorpay-webhook/",
        views.razorpay_webhook,
        name="razorpay_webhook"
    ),

    # Authentication - connected to email OTP system
    path(
        "register/",
        auth_views.register,
        name="Register"
    ),
    path(
        "login/",
        auth_views.user_login,
        name="Login"
    ),
    path(
        "logout/",
        auth_views.user_logout,
        name="Logout"
    ),

    # Customer dashboard
    path("dashboard/", views.dashboard, name="CustomerDashboard"),
    path("edit-profile/", views.edit_profile, name="EditProfile"),
    path("change-password/", views.change_password, name="ChangePassword"),

    # Orders
    path(
        "order/<int:order_id>/",
        views.order_detail,
        name="OrderDetail"
    ),
    path(
        "order/<int:order_id>/cancel/",
        views.cancel_order,
        name="CancelOrder"
    ),
]
