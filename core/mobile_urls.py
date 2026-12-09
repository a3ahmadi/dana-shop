from django.urls import include, path
from rest_framework_simplejwt.views import TokenRefreshView, TokenBlacklistView
from accounts.views import RequestOTPBase, VerifyOTPBase, ProfileView
from payment.views import CreatePaymentAPIView

app_name = "mobile"
urlpatterns = [
    path("accounts/otp/request/", RequestOTPBase.as_view(), name="request-otp"),
    path("accounts/otp/verify/", VerifyOTPBase.as_view(), name="verify-otp"),
    path("accounts/token/refresh/", TokenRefreshView.as_view(), name="refresh"),
    path("accounts/logout/", TokenBlacklistView.as_view(), name="logout"),
    path("accounts/profile/", ProfileView.as_view(), name="profile"),
    path("", include("products.urls")),
    path("cart/", include("cart.urls")),
    path("addresses/", include("addresses.urls")),
    path("checkout/", include("checkouts.urls")),
    path("orders/", include("orders.urls")),
    path("payments/create/", CreatePaymentAPIView.as_view()),
]
