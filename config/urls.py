from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include("contas.urls")),
    path("api/v1/", include("meteo_go.urls")),
]