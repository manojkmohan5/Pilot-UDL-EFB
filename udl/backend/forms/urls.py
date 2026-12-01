"""Forms for signed-in people. Mounted at /api/forms/."""
from django.urls import path

from . import views

urlpatterns = [
    path("", views.FormsView.as_view(), name="forms"),
    path("inbox/", views.InboxView.as_view(), name="forms-inbox"),
    path("unread/", views.UnreadView.as_view(), name="forms-unread"),
    path("submissions/<int:pk>/", views.SubmissionView.as_view(), name="forms-submission"),
    path("submissions/<int:pk>/handle/", views.HandleView.as_view(), name="forms-handle"),
    path("<int:pk>/", views.FormView.as_view(), name="form"),
    path("<int:pk>/submit/", views.SubmitView.as_view(), name="form-submit"),
]
