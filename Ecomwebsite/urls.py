from django.contrib import admin
from django.views.generic import RedirectView
from django.urls import path, include
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularSwaggerView,
)
from . import views

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', RedirectView.as_view(url='/shop/', permanent=False)),
    path('shop/', include('shop.urls')),
    path('blog/', include('blog.urls')),
    path('api/', include('api.urls')),
    path(
        'api/schema/',
        SpectacularAPIView.as_view(),
        name='schema',
    ),
    path(
        'api/docs/',
        SpectacularSwaggerView.as_view(url_name='schema'),
        name='swagger-ui',
    ),
    path('account/', include('authentication.urls')),
]