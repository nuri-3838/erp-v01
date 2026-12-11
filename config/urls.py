"""URL yapılandırması."""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from core.views import GirisView

urlpatterns = [
    path(settings.ADMIN_URL, admin.site.urls),
    path("login/", GirisView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("", include("core.urls")),
]

# Yüklenen görseller: DEBUG'da Django servis eder; prod'da nginx /media/ alias.
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
