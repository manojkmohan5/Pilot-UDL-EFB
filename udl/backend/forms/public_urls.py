"""Forms for pilot apps. Mounted at /api/public/forms/."""
from django.urls import path

from . import public

urlpatterns = [
    path("", public.PublicFormsView.as_view(), name="public-forms"),
    path("<int:pk>/submissions/", public.PublicSubmitView.as_view(), name="public-form-submit"),
]
