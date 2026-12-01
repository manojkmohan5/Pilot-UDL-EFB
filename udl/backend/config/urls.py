"""URL map. Each workstream owns the include for its own app; TL owns this file."""
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("core.urls")),                   # auth, users, documents, revisions (TL)
    path("api/ingest/", include("ingest.urls")),          # WS1
    path("api/library/", include("library.urls")),       # WS2
    path("api/review/", include("review.urls")),         # WS3
    path("api/release/", include("release.urls")),       # WS4 (internal)
    path("api/forms/", include("forms.urls")),           # fillable forms (TL)
    path("api/public/forms/", include("forms.public_urls")),  # forms for pilot apps (TL)
    path("api/public/", include("release.public_urls")), # WS4 (EFB-facing, read-only)
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="docs"),
]
