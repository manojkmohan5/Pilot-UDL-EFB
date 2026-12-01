# WS3 (PS): compare and review. Mounted at /api/review/.
from django.urls import path

from . import views

urlpatterns = [
    path("compare/", views.CompareView.as_view(), name="review-compare"),
    path(
        "compare/<int:from_id>/<int:to_id>/topics/<str:node_id>/",
        views.TopicDetailView.as_view(),
        name="review-compare-topic",
    ),
    path("compare/<int:from_id>/<int:to_id>/key-check/", views.KeyCheckView.as_view(), name="review-key-check"),
    path("compare/<int:from_id>/<int:to_id>/reviewed/", views.ReviewMarksView.as_view(), name="review-marks"),
    path(
        "compare/<int:from_id>/<int:to_id>/reviewed/<str:node_id>/",
        views.ReviewMarkView.as_view(),
        name="review-mark",
    ),
    path("changes/", views.ChangesView.as_view(), name="review-changes"),
    path("queue/", views.QueueView.as_view(), name="review-queue"),
    path("revisions/<int:pk>/", views.ReviewRevisionView.as_view(), name="review-revision"),
    path("revisions/<int:pk>/submit/", views.SubmitView.as_view(), name="review-submit"),
    path("revisions/<int:pk>/withdraw/", views.WithdrawView.as_view(), name="review-withdraw"),
    path("revisions/<int:pk>/approve/", views.ApproveView.as_view(), name="review-approve"),
    path("revisions/<int:pk>/request-changes/", views.RequestChangesView.as_view(), name="review-request-changes"),
    path("revisions/<int:pk>/comments/", views.CommentsView.as_view(), name="review-comments"),
    path("revisions/<int:pk>/decisions/", views.DecisionsView.as_view(), name="review-decisions"),
]
