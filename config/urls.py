"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include
from . import settings
from django.conf.urls.static import static
from payment.views import PaymentStartFailureView

urlpatterns = [
    path('admin/', admin.site.urls),
    path('payment/fail/<int:order_id>/', PaymentStartFailureView.as_view(), name='payment-start-failed'),

    path("api/mobile/v1/", include("core.mobile_urls")),

    # API
    path('api/v1/accounts/', include('accounts.urls')),
    path("api/v1/",include("products.urls")),
    path("api/v1/cart/",include("cart.urls")),
    path("api/v1/addresses/", include("addresses.urls")),
    path("api/v1/checkout/",include("checkouts.urls")),
    path("api/v1/orders/",include("orders.urls")),
    path("api/v1/payments/",include("payment.urls")),

    # Frontend
    path("", include("storefront.urls")),

]+static(settings.MEDIA_URL,document_root=settings.MEDIA_ROOT)
