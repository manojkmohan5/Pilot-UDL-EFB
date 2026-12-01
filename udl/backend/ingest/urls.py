# WS1 (TJ): upload and checks. Mounted at /api/ingest/.
from django.urls import path

from . import views

urlpatterns = [
    path("check/", views.CheckView.as_view(), name="ingest-check"),
    path("upload/", views.UploadView.as_view(), name="ingest-upload"),
    path("publish/", views.PublishView.as_view(), name="ingest-publish"),
    path("revisions/<int:pk>/pdf/", views.RevisionPdfView.as_view(), name="ingest-revision-pdf"),
    path("uploads/", views.UploadsView.as_view(), name="ingest-uploads"),
]
